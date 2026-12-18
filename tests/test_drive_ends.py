"""셔틀 선이 출발·도착 지점에서 옆 골목으로 꺾였다 돌아오는 부분을 펴는지."""
import unittest

from jibeuro import lastmile


def pt(north_m, east_m):   # 기준점에서 남북·동서 m
    return [37.5680 + north_m / 110540, 127.0080 + east_m / 88300]


class StraightenEndsTest(unittest.TestCase):
    def test_hook_at_start_is_straightened(self):
        # 출발: 서쪽 골목으로 60m 들어갔다가 남동쪽으로 큰길에 돌아와 남쪽으로 감
        path = [pt(0, 0), pt(-5, -60), pt(-60, -20), pt(-90, -5), pt(-200, -10), pt(-600, -30), pt(-1200, -60)]
        out = lastmile.straighten_ends(path)
        self.assertEqual(out[0], path[0])
        self.assertNotIn(pt(-5, -60), out)
        self.assertEqual(out[-1], path[-1])
        self.assertLess(len(out), len(path))

    def test_hook_at_end_is_straightened(self):
        path = [pt(0, 0), pt(-5, -60), pt(-60, -20), pt(-90, -5), pt(-200, -10), pt(-600, -30), pt(-1200, -60)][::-1]
        out = lastmile.straighten_ends(path)
        self.assertNotIn(pt(-5, -60), out)
        self.assertEqual(out[0], path[0])
        self.assertEqual(out[-1], path[-1])

    def test_ordinary_corner_is_kept(self):
        # 40m 간 뒤 직각으로 꺾어 큰길을 타는 평범한 출발
        path = [pt(0, 0), pt(0, 40), pt(-80, 40), pt(-300, 40), pt(-900, 45), pt(-1500, 50)]
        self.assertEqual(lastmile.straighten_ends(path), path)

    def test_straight_path_is_kept(self):
        path = [pt(-i * 100, 0) for i in range(8)]
        self.assertEqual(lastmile.straighten_ends(path), path)


if __name__ == "__main__":
    unittest.main()
