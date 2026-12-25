# crc

Don't ask me, I don't know what I'm doing
[.](https://invalidunit.github.io/crc_bark/)

## Running the monitor

Settings remain in `Library/Preferences`. The workflow reads the existing
`_KEY` Actions secret only in the monitor step. The implementation uses Python 3
and curl on Ubuntu. Run `python3 -m unittest -v` for offline tests. Select
**preview** under Run workflow to check live data without saving or notifying.
Local previews use `DRY_RUN=1 python3 monitor.py`.

Individual source errors appear as warnings. No usable results, a failed
notification or a failed cache commit fails the run. The separate daily
cleanup targets completed main.yml runs older than seven days. Manually
running cleanup only lists the count.

CRC uses GNU sort with en_US.UTF-8 collation and zstd. Preview on Ubuntu
before deploying changes to version selection. Other platforms may report
different versions. The mafu.dev migration keeps the original cache key.
