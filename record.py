"""Record the day's forecasts and headlines: data/forecasts.csv (the Forecast check) and data/headlines.json (the New
marks). GitHub Actions runs it once a day, after the collect steps and before build.py. No network.

Usage:
  python record.py            write both files for the newest snapshot in data/
Exit codes: 0 written, 1 the data can't make the page (the reason is printed).
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python -I leaves the script folder off the path
import nmm_page  # noqa: E402


def main(argv=None):
    argparse.ArgumentParser(description="Write the newest snapshot's forecasts (data/forecasts.csv) and headlines "
                                        "(data/headlines.json). No network.").parse_args(argv)
    try:
        snapshot = nmm_page.record()
    except nmm_page.DataError as e:
        print(f"record: {e}", file=sys.stderr)
        return 1
    print(f"record: wrote data/forecasts.csv and data/headlines.json for snapshot {snapshot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
