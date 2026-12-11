import sys

from sutramotion.jobs.cancellation import run_process


def test_process_output_in_utf8_is_read_whole():
    # Byte 0x8f is undefined in Windows cp1252; MuseTalk's progress bars print such characters.
    script = "import sys; sys.stdout.buffer.write('█ 50%'.encode()); sys.stderr.buffer.write('ok ✓'.encode())"
    result = run_process([sys.executable, "-c", script], timeout=30)
    assert result.returncode == 0
    assert result.stdout == "█ 50%" and result.stderr == "ok ✓"
