"""Build the page with SiteKit: site.py -> docs\\ (index.html, hashed assets, preview image, sitekit.json). No network.

Usage:
  python build.py --no-deny          what GitHub Actions runs (after record.py), with the kit copy in vendor\\sitekit
  python -I build.py                 a local build (the kit in ..\\tools\\sitekit when that folder exists)
  python -I build.py --local <folder>   put docs back to the committed page, git pull, build, then copy the whole
                                        docs folder to <folder>
  python -I build.py --local            the same, with the folder taken from the NEXUS_METRICS_LOCAL_DIR environment variable
  python -I build.py --local <folder> --top <folder or top_mods.json>   preview Part 4 from data collected elsewhere

Every other option (--date, --draft, --no-deny, --verbose) goes to the kit's build. The build only reads data\\;
record.py writes the day's forecasts and headlines. Exit codes: 0 built, 1 the build or the local copy failed,
2 bad input.
"""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_KIT = os.path.join(os.path.dirname(HERE), "tools", "sitekit")     # this PC
VENDOR_KIT = os.path.join(HERE, "vendor", "sitekit", "sitekit")          # GitHub Actions (sitekit vendor)
sys.path.insert(0, TOOLS_KIT if os.path.isdir(TOOLS_KIT) else VENDOR_KIT)
import sitekit  # noqa: E402

SITE = os.path.join(HERE, "docs")      # the built site (SITE["out"] in site.py)
LOCAL_ENV = "NEXUS_METRICS_LOCAL_DIR"   # local preview folder when --local is given without one
TOP_ENV = "NEXUS_METRICS_TOP"           # site.py reads it: the Part 4 preview data


def inside(path, root):
    """True when path is root or a folder inside it, after links and short names are resolved."""
    p, r = (os.path.normcase(os.path.realpath(x)) for x in (path, root))
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:   # different drives
        return False


def local_dir(arg, environ=None):
    """The --local preview folder: the option's value, else $NEXUS_METRICS_LOCAL_DIR, else None.
    arg is None when --local wasn't given at all, and "" when it was given without a folder.
    The folder comes back as an absolute path (spaces around it removed, ~ expanded); a relative one is taken from
    the current folder."""
    if arg is None:
        return None
    environ = os.environ if environ is None else environ
    value = arg.strip() or environ.get(LOCAL_ENV, "").strip()
    return os.path.abspath(os.path.expanduser(value)) if value else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build docs\\index.html from data\\ with SiteKit (no network). Other "
                                             "options (--date, --draft, --no-deny, --verbose) go to the kit's build.")
    ap.add_argument("--local", nargs="?", const="", metavar="FOLDER",
                    help="local preview: git pull first, build, and copy the docs folder to FOLDER (or to "
                         f"${LOCAL_ENV} when FOLDER is left out)")
    ap.add_argument("--top", help="top_mods.json (or its folder) to use instead of data/top_mods.json (previews)")
    args, rest = ap.parse_known_args(argv)
    out_dir = local_dir(args.local)
    if args.local is not None and not out_dir:
        ap.error(f"--local needs a folder: give --local <folder> or set the {LOCAL_ENV} environment variable")
    if out_dir and inside(out_dir, HERE):
        ap.error(f"--local {out_dir} is inside this repo (the page is built in its docs folder): give a folder outside it")
    if args.top:
        os.environ[TOP_ENV] = os.path.abspath(args.top)
    if out_dir:
        # A preview build (--top, --draft) leaves docs\ changed, and the daily commit changes the same files, so
        # git pull would refuse. docs\ is rebuilt below anyway: put back the committed page first.
        subprocess.run(["git", "-C", HERE, "checkout", "--", "docs"], capture_output=True, text=True)
        r = subprocess.run(["git", "-C", HERE, "pull", "--ff-only", "--quiet"], capture_output=True, text=True)
        if r.returncode != 0:
            print("build: git pull failed (building from local data):", (r.stderr or r.stdout).strip()[:300])
    code = sitekit.main(["build", HERE] + rest)
    if code or not out_dir:
        return code
    try:
        shutil.copytree(SITE, out_dir, dirs_exist_ok=True)
    except OSError as e:
        print(f"build: local copy to {out_dir} failed: {e}. Check that the folder can be made and written to.")
        return 1
    print(f"build: copied {SITE} to {out_dir} (open {os.path.join(out_dir, 'index.html')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
