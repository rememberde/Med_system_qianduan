"""probe_rules 单元测试。纯标准库（shapely 缺失时相关用例自动跳过）。

运行：
    python scripts/test_probe_rules.py            # 宿主机
    docker exec flask-app python /app/scripts/test_probe_rules.py
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import probe_rules as R  # noqa: E402


def make_rule(**overrides):
    rule = {
        "probe_code": "TEST",
        "rule_version": 1,
        "cell_red_min": 2,
        "cell_green_min": 1,
        "cell_yellow_min": None,
        "region_abnormal_ratio": 0.5,
        "region_comparator": ">=",
        "case_combine": "any",
        "enabled": 1,
    }
    rule.update(overrides)
    return rule


class JudgeCellTest(unittest.TestCase):
    def test_normal_cell(self):
        self.assertIs(R.judge_cell(2, 1, 0, make_rule()), False)

    def test_above_lower_bound_is_normal(self):
        # 下限语义：3 红 2 绿仍正常
        self.assertIs(R.judge_cell(3, 2, 0, make_rule()), False)

    def test_red_short(self):
        self.assertIs(R.judge_cell(1, 1, 0, make_rule()), True)

    def test_green_short(self):
        self.assertIs(R.judge_cell(2, 0, 0, make_rule()), True)

    def test_yellow_ignored_by_default(self):
        self.assertIs(R.judge_cell(2, 1, 9, make_rule()), False)

    def test_yellow_participates_when_configured(self):
        rule = make_rule(cell_yellow_min=1)
        self.assertIs(R.judge_cell(2, 1, 0, rule), True)
        self.assertIs(R.judge_cell(2, 1, 1, rule), False)

    def test_no_rule(self):
        self.assertIsNone(R.judge_cell(2, 1, 0, None))

    def test_disabled_rule(self):
        self.assertIsNone(R.judge_cell(2, 1, 0, make_rule(enabled=0)))

    def test_rule_without_any_constraint(self):
        rule = make_rule(cell_red_min=None, cell_green_min=None, cell_yellow_min=None)
        self.assertIsNone(R.judge_cell(0, 0, 0, rule))

    def test_string_numbers(self):
        self.assertIs(R.judge_cell("2", "1", "0", make_rule()), False)


class PatternStatsTest(unittest.TestCase):
    def test_parse_key(self):
        self.assertEqual(R.parse_pattern_key("2,1,0"), (2, 1, 0))
        self.assertIsNone(R.parse_pattern_key("2,1"))
        self.assertIsNone(R.parse_pattern_key("a,b,c"))
        self.assertIsNone(R.parse_pattern_key("-1,0,0"))

    def test_build_weighted_by_cell_count(self):
        cells = [
            {"red": 2, "green": 1, "yellow": 0, "cell_count": 3},
            {"red": 2, "green": 1, "yellow": 0, "cell_count": 1},
            {"red": 1, "green": 0, "yellow": 0, "cell_count": 2},
        ]
        self.assertEqual(R.build_pattern_stats(cells), {"2,1,0": 4, "1,0,0": 2})

    def test_load_json_text(self):
        self.assertEqual(R.load_pattern_stats(json.dumps({"2,1,0": 5})), {"2,1,0": 5})
        self.assertEqual(R.load_pattern_stats(""), {})
        self.assertEqual(R.load_pattern_stats("{bad json"), {})


class AggregateRegionTest(unittest.TestCase):
    def test_ge_boundary_is_positive(self):
        # 38 正常 + 62 异常 = 100，占比正好 0.5 -> >= 判阳性
        stats = {"2,1,0": 38, "1,1,0": 62}
        out = R.aggregate_region(stats, make_rule())
        self.assertEqual(out["total_cells"], 100)
        self.assertEqual(out["abnormal_cells"], 62)
        self.assertEqual(out["ratio"], 0.62)
        self.assertEqual(out["verdict"], "positive")

    def test_ge_exact_half_is_positive(self):
        stats = {"2,1,0": 50, "0,0,0": 50}
        out = R.aggregate_region(stats, make_rule(region_comparator=">="))
        self.assertEqual(out["ratio"], 0.5)
        self.assertEqual(out["verdict"], "positive")

    def test_gt_exact_half_is_negative(self):
        stats = {"2,1,0": 50, "0,0,0": 50}
        out = R.aggregate_region(stats, make_rule(region_comparator=">"))
        self.assertEqual(out["ratio"], 0.5)
        self.assertEqual(out["verdict"], "negative")

    def test_invalid_comparator_falls_back_to_ge(self):
        stats = {"2,1,0": 50, "0,0,0": 50}
        out = R.aggregate_region(stats, make_rule(region_comparator="!="))
        self.assertEqual(out["verdict"], "positive")

    def test_weighted_abnormal(self):
        # 一个轮廓代表 3 个细胞，异常时计 3
        stats = {"2,1,0": 7, "1,1,0": 3}
        out = R.aggregate_region(stats, make_rule())
        self.assertEqual(out["total_cells"], 10)
        self.assertEqual(out["abnormal_cells"], 3)
        self.assertEqual(out["ratio"], 0.3)
        self.assertEqual(out["verdict"], "negative")

    def test_no_rule(self):
        out = R.aggregate_region({"2,1,0": 10}, None)
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["reason"], "no_rule")
        self.assertIsNone(out["abnormal_cells"])
        self.assertEqual(out["total_cells"], 10)

    def test_disabled_rule_is_no_rule(self):
        out = R.aggregate_region({"2,1,0": 10}, make_rule(enabled=0))
        self.assertEqual(out["reason"], "no_rule")
        self.assertIsNone(out["verdict"])

    def test_no_cells(self):
        out = R.aggregate_region({}, make_rule(), total_cells=0)
        self.assertEqual(out["reason"], "no_cells")
        self.assertIsNone(out["verdict"])

    def test_no_pattern_but_cells_exist(self):
        # 历史快照未回填：有细胞数但没有分布 -> 未判定，不能当阴性
        out = R.aggregate_region({}, make_rule(), total_cells=120)
        self.assertEqual(out["reason"], "no_pattern")
        self.assertIsNone(out["verdict"])

    def test_bad_pattern(self):
        out = R.aggregate_region({"x,y,z": 5}, make_rule())
        self.assertEqual(out["reason"], "bad_pattern")
        self.assertEqual(out["invalid_patterns"], 1)

    def test_cells_mismatch_flag(self):
        out = R.aggregate_region({"2,1,0": 80}, make_rule(), total_cells=100)
        self.assertTrue(out["cells_mismatch"])
        self.assertEqual(out["total_cells"], 80)

    def test_json_text_input(self):
        out = R.aggregate_region('{"2,1,0": 4, "0,0,0": 6}', make_rule())
        self.assertEqual(out["total_cells"], 10)
        self.assertEqual(out["verdict"], "positive")

    def test_invalid_threshold_falls_back_to_default(self):
        # 阈值配成 1.5 属于非法，回落 0.5；若被 clamp 成 1.0 就会误判阴性
        out = R.aggregate_region({"2,1,0": 5, "0,0,0": 5}, make_rule(region_abnormal_ratio=1.5))
        self.assertEqual(out["ratio"], 0.5)
        self.assertEqual(out["verdict"], "positive")


class CombineCaseTest(unittest.TestCase):
    def test_any_positive(self):
        out = R.combine_case(["negative", "positive"], "any")
        self.assertEqual(out["verdict"], "positive")

    def test_any_all_negative(self):
        out = R.combine_case(["negative", "negative"], "any")
        self.assertEqual(out["verdict"], "negative")

    def test_any_with_undetermined_is_undetermined(self):
        out = R.combine_case(
            [{"verdict": "negative"}, {"verdict": None, "reason": "no_pattern"}], "any"
        )
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["reason"], "undetermined")

    def test_all_positive(self):
        out = R.combine_case(["positive", "positive"], "all")
        self.assertEqual(out["verdict"], "positive")

    def test_all_one_negative(self):
        out = R.combine_case(["positive", "negative"], "all")
        self.assertEqual(out["verdict"], "negative")

    def test_all_with_undetermined(self):
        out = R.combine_case(
            [{"verdict": "positive"}, {"verdict": None, "reason": "no_rule"}], "all"
        )
        self.assertIsNone(out["verdict"])

    def test_all_regions_no_cells(self):
        out = R.combine_case([{"verdict": None, "reason": "no_cells"}], "any")
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["reason"], "no_cells")

    def test_all_regions_no_rule(self):
        out = R.combine_case([{"verdict": None, "reason": "no_rule"}], "any")
        self.assertEqual(out["reason"], "no_rule")

    def test_no_regions(self):
        out = R.combine_case([], "any")
        self.assertEqual(out["reason"], "no_regions")

    def test_unknown_mode_falls_back_to_any(self):
        out = R.combine_case(["negative", "positive"], "whatever")
        self.assertEqual(out["case_combine"], "any")
        self.assertEqual(out["verdict"], "positive")


class _ShapelyBase(unittest.TestCase):
    def setUp(self):
        try:
            import shapely  # noqa: F401
        except ImportError:
            self.skipTest("shapely 未安装")


class AssignPointsTest(_ShapelyBase):
    CELL_A = {"key": "a", "coords": [[0, 0], [100, 0], [100, 100], [0, 100]]}
    CELL_B = {"key": "b", "coords": [[200, 0], [300, 0], [300, 100], [200, 100]]}

    def test_points_assigned(self):
        points = [
            {"x": 10, "y": 10, "color": "red"},
            {"x": 20, "y": 20, "color": "red"},
            {"x": 30, "y": 30, "color": "green"},
            {"x": 210, "y": 10, "color": "1"},
        ]
        out = R.assign_points_to_cells(points, [self.CELL_A, self.CELL_B])
        self.assertFalse(out["failed"], out)
        self.assertEqual(out["assigned_points"], 4)
        self.assertEqual(out["cells"]["a"], {"red": 2, "green": 1, "yellow": 0, "unknown": 0})
        self.assertEqual(out["cells"]["b"], {"red": 0, "green": 1, "yellow": 0, "unknown": 0})

    def test_point_outside_all_cells(self):
        points = [{"x": 500, "y": 500, "color": "red"}]
        out = R.assign_points_to_cells(points, [self.CELL_A])
        self.assertEqual(out["assigned_points"], 0)
        self.assertTrue(out["failed"])
        self.assertEqual(out["reason"], "low_assignment")

    def test_low_ratio_is_failed(self):
        points = [{"x": 10, "y": 10, "color": "red"}] + [
            {"x": 900, "y": 900, "color": "red"} for _ in range(9)
        ]
        out = R.assign_points_to_cells(points, [self.CELL_A])
        self.assertEqual(out["assigned_ratio"], 0.1)
        self.assertTrue(out["failed"])
        self.assertEqual(out["reason"], "low_assignment")

    def test_no_points(self):
        out = R.assign_points_to_cells([], [self.CELL_A])
        self.assertFalse(out["failed"])
        self.assertEqual(out["reason"], "no_points")

    def test_no_cells(self):
        out = R.assign_points_to_cells([{"x": 1, "y": 1}], [])
        self.assertTrue(out["failed"])
        self.assertEqual(out["reason"], "no_cells")

    def test_unknown_color(self):
        out = R.assign_points_to_cells([{"x": 10, "y": 10, "color": "blue"}], [self.CELL_A])
        self.assertEqual(out["cells"]["a"]["unknown"], 1)

    def test_cell_count_one_polygon_many_cells_not_split(self):
        # AI 点分配只管几何归属，细胞数加权在 build_pattern_stats 里做
        out = R.assign_points_to_cells([{"x": 10, "y": 10, "color": "red"}], [self.CELL_A])
        self.assertEqual(out["cells"]["a"]["red"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
