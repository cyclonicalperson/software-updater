import logging
import subprocess
import asyncio
from PyQt6.QtCore import QObject, pyqtSignal

import gui_functions as gf
from gui_functions import winget_cmd


# Streamed-output phase markers (spike-proven stable winget lines; piped
# winget emits no % at all, so phase text is the only liveness signal).
_PHASE_MARKERS = (
    ("downloading", "downloading http"),
    ("installing", "successfully verified installer hash"),
    ("installing", "starting package install"),
)


class UpdateManager(QObject):
    update_progress = pyqtSignal(int, str)
    update_app_being_processed = pyqtSignal(str)
    # (app_id, phase) with phase in {"unknown", "downloading",
    # "installing", "verifying"}; emitted on phase changes only.
    app_progress = pyqtSignal(str, str)
    completed = pyqtSignal()

    def __init__(self, concurrent_limit, silent=True, accept_agreements=True, timeout_minutes=30,
                 retry_other_scope=True):
        super().__init__()
        self.silent = silent
        self.accept_agreements = accept_agreements
        self.retry_other_scope = retry_other_scope
        self.timeout_seconds = timeout_minutes * 60 if timeout_minutes else None
        self.active = True
        self.lock = asyncio.Lock()  # Add a lock for shared variables
        self.semaphore = asyncio.Semaphore(concurrent_limit)  # Limit number of concurrent updates
        self.completed_count = 0  # Initialize count of completed updates
        self.total_apps = 0  # Total number of apps to update
        self.stop_requested = False  # Track whether stopping updates was requested
        self._processes: set = set()  # live winget subprocesses (for stop/timeout kill)

    def request_stop(self):
        """Stop flag + actively terminate running winget processes."""
        self.stop_requested = True
        for proc in list(self._processes):
            try:
                proc.terminate()
            except Exception:
                pass

    async def check_and_install(self, app_list):
        """Main update process with progress tracking and concurrency control."""
        try:
            self.total_apps = len(app_list)
            self.completed_count = 0  # Reset completed count
            logging.info(f"Total apps to update: {self.total_apps}")

            tasks = []

            for app in app_list:
                if self.stop_requested:
                    logging.info("Update process stopped by user.")
                    self.update_progress.emit(int((self.completed_count / self.total_apps) * 100),
                                              "<font color='orange'>Update process was stopped.</font>")
                    self.completed.emit()
                    return

                # Don't create the coroutine unless you're definitely using it
                task = self.run_with_semaphore(self.process_app_and_update_status, app)
                tasks.append(task)

            if not self.stop_requested:
                await asyncio.gather(*tasks)

            # Ensure completion signal is emitted when all tasks are done
            if self.completed_count >= self.total_apps:
                self.update_progress.emit(100, "<b>All updates completed!</b>")
                self.completed.emit()
            else:
                logging.warning(f"Completed {self.completed_count} out of {self.total_apps} updates.")
                self.update_progress.emit(int((self.completed_count / self.total_apps) * 100), "Update process was stopped or finished with possible errors.")
                self.completed.emit()

        except Exception as e:
            logging.error(f"System error during update: {e}", exc_info=True)
            self.update_progress.emit(-1, f"System Error: {str(e)}")
            self.completed.emit()

    async def run_with_semaphore(self, func, app):
        """Run a task with semaphore control."""
        async with self.semaphore:
            return await func(app)

    async def process_app_and_update_status(self, app):
        """Process an app and update the progress."""
        if self.stop_requested:
            return

        try:
            self.update_app_being_processed.emit(app['name'])
            self.app_progress.emit(app.get('id', ''), "unknown")
            update_status = await self.process_app(app)

            async with self.lock:  # Lock for shared variable updates
                self.completed_count += 1
                progress = int((self.completed_count / self.total_apps) * 100) if self.total_apps > 0 else 100
                self.update_progress.emit(progress, f"{update_status}: {app['name']}")

        except Exception as e:
            logging.error(f"Error processing {app}: {e}", exc_info=True)

    # Outcomes of a single `winget upgrade` attempt.
    (SUCCESS, NO_UPGRADE, NOT_FOUND, FAILED,
     NO_APPLICABLE, NEEDS_ADMIN, CANCELLED, RESTART_REQUIRED, TIMEOUT, VERIFIED,
     USER_SCOPE_ADMIN, TECH_CHANGED, UNKNOWN_VERSION) = (
        "success", "no_upgrade", "not_found", "failed",
        "no_applicable", "needs_admin", "cancelled", "restart_required", "timeout", "verified",
        "user_scope_admin", "tech_changed", "unknown_version")

    async def process_app(self, app):
        """Handle each app update, returning a status the GUI shows verbatim."""
        try:
            logging.info(f"Updating {app['name']} using winget.")
            outcome = await self.winget_update(app)
            # SUCCESS alone is only "installer reported success": winget's
            # installer can exit 0 while making no version change (e.g.
            # OneDrive: winget log shows "0 changes to ARP"). VERIFIED is
            # returned only after an immediate per-app version re-check.
            return {self.SUCCESS: "Installer reported success",
                    self.VERIFIED: "Successfully updated",
                    self.NO_UPGRADE: "Already up to date (no available upgrade)",
                    self.NOT_FOUND: "Could not be updated (package not found by winget)",
                    self.NO_APPLICABLE: "No applicable upgrade found for this system",
                    self.NEEDS_ADMIN: "Needs administrator privileges",
                    self.USER_SCOPE_ADMIN: "Cannot update from administrator context (user-scope package)",
                    self.TECH_CHANGED: "Install technology changed (uninstall old version first)",
                    self.CANCELLED: "Installation cancelled",
                    self.RESTART_REQUIRED: "Installed (restart required)",
                    self.TIMEOUT: "Timed out"}.get(
                        outcome, "Could not be updated")
        except Exception as e:
            logging.error(f"Error processing {app}: {e}", exc_info=True)
            return "Could not be updated"

    async def winget_update(self, app):
        """Try --id first; fall back to --name only if the id wasn't found.

        If the id matched a package, --name would run the identical
        installer again - previously that doubled every failure (e.g.
        ChatGPT's admin error and Viber's no-applicable-upgrade were
        each attempted/downloaded twice).
        """
        outcome = await self.run_winget_update_option(app, "--id")
        if outcome == self.UNKNOWN_VERSION and not self.stop_requested:
            # winget refuses when the installed version is undeterminable
            # (e.g. OpenAL) unless told to proceed anyway; retry once.
            logging.info(f"{app.get('name')} has an undeterminable version; "
                         "retrying with --include-unknown")
            outcome = await self.run_winget_update_option(app, "--id", include_unknown=True)
        if outcome == self.NOT_FOUND and not self.stop_requested:
            outcome = await self.run_winget_update_option(app, "--name")
        # Immediate per-app verification: only a version re-check can
        # turn "installer reported success" into a confirmed update.
        if outcome in (self.SUCCESS, self.RESTART_REQUIRED) and not self.stop_requested:
            self.app_progress.emit(app.get('id', ''), "verifying")
            if await self._verify_version(app) is True:
                return self.VERIFIED
            # Still old (or unknown): retry once with --scope user, but only
            # if the package is actually installed in user scope - retrying
            # a machine-scope install as user would create a duplicate.
            if outcome == self.SUCCESS and self.retry_other_scope and app.get("available"):
                user_version = await self._installed_version(app, scope="user")
                if user_version and user_version != app["available"]:
                    logging.info(f"{app.get('name')} not yet at {app['available']}; retrying with --scope user")
                    retry = await self.run_winget_update_option(app, "--id", scope="user")
                    if await self._verify_version(app) is True:
                        return self.VERIFIED
                    if retry == self.RESTART_REQUIRED:
                        return retry
                else:
                    logging.info(f"{app.get('name')} not installed in user scope - skipping scope retry")
        return outcome

    async def _verify_version(self, app):
        """True/False if winget reports the target/old version, None if unknown."""
        if not app.get("available"):
            return None
        current = await self._installed_version(app)
        return None if current is None else current == app["available"]

    async def _installed_version(self, app, scope=None):
        """Version winget currently reports for this id (or None)."""
        try:
            cmd = winget_cmd("list", "--id", app.get("id", ""), "-e",
                             "--accept-source-agreements", "--disable-interactivity")
            if scope:
                cmd += ["--scope", scope]
            process = await asyncio.create_subprocess_exec(
                *cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self._processes.add(process)
            try:
                out_b, _ = await asyncio.wait_for(process.communicate(),
                                                  timeout=self.timeout_seconds or 60)
            finally:
                self._processes.discard(process)
            for row in gf._winget_table_rows(out_b.decode("utf-8", "replace")):
                if len(row) > 2 and row[1] == app.get("id"):
                    return row[2]
        except Exception:
            return None
        return None

    async def _drain_process(self, process, app):
        """Stream stdout+stderr concurrently, accumulating the exact bytes
        the classifier consumes, and emit `app_progress` on phase changes.

        A reader that errors mid-stream just stops; whatever text was
        accumulated is still classified (fallback per plan).
        """
        out_b, err_b = bytearray(), bytearray()
        state = {"phase": "unknown"}

        def note(chunk: bytes):
            text = chunk.decode("utf-8", "replace").lower()
            for phase, marker in _PHASE_MARKERS:
                if marker in text and state["phase"] != phase:
                    state["phase"] = phase
                    self.app_progress.emit(app.get("id", ""), phase)

        async def drain(stream, sink):
            if stream is None:
                return
            try:
                while True:
                    chunk = await stream.read(4096)
                    if not chunk:
                        break
                    sink.extend(chunk)
                    note(chunk)
            except Exception:
                logging.debug("winget stream reader stopped early", exc_info=True)

        await asyncio.gather(drain(process.stdout, out_b),
                             drain(process.stderr, err_b),
                             process.wait())
        return bytes(out_b), bytes(err_b)

    async def run_winget_update_option(self, app, option, scope=None, include_unknown=False):
        """Run one winget upgrade attempt (argv list, no shell) and classify it."""
        name_or_id = app.get("name" if option == "--name" else "id")
        if not name_or_id:
            return self.NOT_FOUND

        cmd = winget_cmd("upgrade", option, name_or_id)
        if option == "--id":
            cmd.append("--exact")
        if self.silent:
            cmd.append("--silent")
        if self.accept_agreements:
            cmd += ["--accept-source-agreements", "--accept-package-agreements"]
        if scope:
            cmd += ["--scope", scope]
        if include_unknown:
            cmd.append("--include-unknown")
        cmd.append("--disable-interactivity")
        logging.debug("Running: %s", " ".join(cmd))
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self._processes.add(process)
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    self._drain_process(process, app), timeout=self.timeout_seconds)
            except asyncio.TimeoutError:
                logging.warning(f"Timed out after {self.timeout_seconds}s updating "
                                f"{app.get('name', 'Unknown')} ({option}); killing winget")
                try:
                    process.kill()
                except Exception:
                    pass
                return self.TIMEOUT
        except Exception as e:
            logging.warning(f"Failed using {option} for {app.get('name', 'unknown')}: {e}")
            return self.FAILED
        finally:
            if process is not None:
                self._processes.discard(process)

        out = stdout_b.decode("utf-8", "replace")
        err = stderr_b.decode("utf-8", "replace")
        combined = out + err
        # winget exits 0 for "already up to date" too, so check text first;
        # the old code treated any rc==0/"Success" as a real update.
        if "No installed package found" in combined or "No package found matching" in combined:
            return self.NOT_FOUND
        if "No available upgrade found" in combined or "No newer package versions" in combined:
            return self.NO_UPGRADE
        # Distinct, actionable failures seen in practice:
        if "version number cannot be determined" in combined \
                or "--include-unknown" in combined:
            # 0x8a15002b variant: installed version unknown (e.g. OpenAL);
            # winget only upgrades it with --include-unknown.
            return self.UNKNOWN_VERSION
        if "No applicable upgrade found" in combined:
            # 0x8a15002b: newer version exists in the source but does
            # not apply to this OS/arch/requirements (e.g. Viber).
            return self.NO_APPLICABLE
        if "administrator privileges are required" in combined or "0x80073d28" in combined.lower():
            # 0x80073d28: packaged-service registration needs elevation.
            return self.NEEDS_ADMIN
        if "not permitted from an administrator context" in combined:
            # Elevated winget cannot touch user-scope packages
            # (e.g. WindowsAppRuntime installed per-user).
            return self.USER_SCOPE_ADMIN
        if "install technology is different" in combined:
            return self.TECH_CHANGED
        if "You cancelled the installation" in combined or "Installation abandoned" in combined \
                or "operation was canceled by the user" in combined \
                or "operation was cancelled by the user" in combined:
            return self.CANCELLED
        if process.returncode in (3010, 1641):
            # ERROR_SUCCESS_REBOOT_REQUIRED / ERROR_SUCCESS_REBOOT_INITIATED
            logging.info(f"{app.get('name', 'Unknown')} installed, restart required (rc={process.returncode})")
            return self.RESTART_REQUIRED
        if process.returncode == 0 and "Successfully installed" in combined:
            logging.info(f"Successfully updated {app.get('name', 'Unknown')}")
            return self.SUCCESS
        if process.returncode == 0 and "Success" in combined:
            return self.SUCCESS
        # Log the tail: installer errors are reported at the end of output.
        logging.warning(f"Update for {app.get('name', 'Unknown')} failed (rc={process.returncode}): {combined.strip()[-800:]}")
        return self.FAILED
