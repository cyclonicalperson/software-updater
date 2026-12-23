import gui_functions as gf

SAMPLE = """\
Name                                      Id                            Version          Available        Source
----------------------------------------------------------------------------------------------------------------
7-Zip 25.01 (x64)                         7zip.7zip                     25.01            26.06            winget
WindowsAppRuntime.2                       Microsoft.WindowsAppRuntime.2 2.6.5.0          2.7.0            winget
2 upgrades available.
1 package(s) have version numbers that cannot be determined. Use --include-unknown to see all results.
"""


def test_table_rows_use_header_offsets():
    rows = gf._winget_table_rows(SAMPLE)
    assert rows[0] == ["7-Zip 25.01 (x64)", "7zip.7zip", "25.01", "26.06", "winget"]
    # Long id leaves a single space before Version -- offset slicing handles it.
    assert rows[1][1] == "Microsoft.WindowsAppRuntime.2"
    assert rows[1][2] == "2.6.5.0" and rows[1][3] == "2.7.0"


def test_pin_summary_line_not_a_row():
    out = SAMPLE + "1 package(s) have pins that prevent upgrade. Use the 'winget pin' command to view and edit pins.\n"
    rows = gf._winget_table_rows(out)
    assert len(rows) == 2
    assert all("pins that prevent" not in r[0] for r in rows)


def test_table_rows_no_header():
    assert gf._winget_table_rows("hello\nworld\n") == []


def test_dedupe_apps():
    apps = [
        {"id": "A.B", "version": "1", "source": "winget", "available": ""},
        {"id": "A.B", "version": "1", "source": "winget", "available": "2"},
        {"id": "A.B", "version": "1", "source": "winget", "available": ""},
        {"id": "C.D", "version": "1", "source": "winget", "available": ""},
    ]
    out = gf._dedupe_apps(apps)
    assert len(out) == 2
    assert [a["available"] for a in out if a["id"] == "A.B"] == ["2"]


def test_parse_pinned_ids():
    out = (
        "Name              Id        Version Source Pin type\n"
        "---------------------------------------------------\n"
        "7-Zip 26.06 (x64) 7zip.7zip 26.06   winget Gating   25.01\n"
    )
    assert gf._parse_pinned_ids(out) == {"7zip.7zip"}
    assert gf._parse_pinned_ids("There are no pins configured.") == set()
    assert gf._parse_pinned_ids("") == set()


def test_parse_version():
    assert gf._parse_version("Windows Package Manager v1.30.320") == (1, 30, 320)
    assert gf._parse_version("garbage") is None
