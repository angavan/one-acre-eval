"""A run that is stopped partway and continued must end exactly like one that never stopped."""
import shutil
import unittest

from oneacre.play import checkpoint
from oneacre.play.baselines import fixed
from oneacre.data import load_data
from oneacre.play.log import RunLog
from oneacre.play.runner import play

DATA = load_data()


class Killed(BaseException):
    pass


class TestResume(unittest.TestCase):
    def test_stop_and_continue_matches_straight_run(self):
        a = RunLog("test-straight")
        _, straight = play(DATA, 2, fixed, 12, a, "t")
        a.close()

        def kill(farm, nw):
            if farm.week == 5:
                raise Killed
        b = RunLog("test-stopped")
        with self.assertRaises(Killed):
            play(DATA, 2, fixed, 12, b, "t", after_week=kill)
        b._fh.write('{"t": "half-finished week"}\n')
        b.close()

        note = checkpoint.info(b.dir)
        c = RunLog(folder=b.dir, keep_bytes=note["log_bytes"])
        _, resumed = play(DATA, 2, None, 12, c, "t", resume=checkpoint.load(b.dir, c))
        c.close()
        log_text = (b.dir / "log.jsonl").read_text(encoding="utf-8")
        shutil.rmtree(a.dir)
        shutil.rmtree(b.dir)

        self.assertEqual(straight["final_net_worth"], resumed["final_net_worth"])
        self.assertEqual(resumed["weeks_played"], 12)
        self.assertNotIn("half-finished week", log_text)
        self.assertEqual(log_text.count('"t": "snapshot"'), 12)


if __name__ == "__main__":
    unittest.main()
