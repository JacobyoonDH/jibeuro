"""가까운 도보 구간에서 길찾기가 블록을 도는 경로를 주면 곧은 길로 어림하는지."""
import unittest
from unittest import mock

from jibeuro import lastmile


class WalkDetourTest(unittest.TestCase):
    A, B = [37.5216, 126.9243], [37.5220, 126.9250]   # 약 75m

    def test_short_walk_with_long_detour_uses_straight_line(self):
        far = {"sec": 600, "m": 520, "path": [self.A, [37.5230, 126.9243], [37.5230, 126.9250], self.B]}
        with mock.patch.object(lastmile.routing, "route", return_value=far):
            m, path, dist, approx = lastmile.walk(self.A, self.B)
        self.assertTrue(approx)
        self.assertEqual(path, [self.A, self.B])
        self.assertLess(dist, 150)
        self.assertLessEqual(m, 2)

    def test_normal_route_is_kept(self):
        ok = {"sec": 80, "m": 95, "path": [self.A, [37.5218, 126.9247], self.B]}
        with mock.patch.object(lastmile.routing, "route", return_value=ok):
            m, path, dist, approx = lastmile.walk(self.A, self.B)
        self.assertFalse(approx)
        self.assertEqual(dist, 95)


if __name__ == "__main__":
    unittest.main()
