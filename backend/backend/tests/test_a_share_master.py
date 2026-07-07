import unittest

from app.services.a_share_master import parse_security_row


class AShareMasterTest(unittest.TestCase):
    def test_parse_security_row(self) -> None:
        row = parse_security_row({"f12": "600519", "f14": "贵州茅台", "f100": "白酒Ⅱ"})

        self.assertIsNotNone(row)
        self.assertEqual(row["exchange"], "SH")
        self.assertEqual(row["industry"], "白酒Ⅱ")
        self.assertFalse(row["is_st"])

    def test_parse_security_row_marks_st(self) -> None:
        row = parse_security_row({"f12": "600001", "f14": "*ST示例", "f100": "示例"})

        self.assertTrue(row["is_st"])

    def test_parse_security_row_rejects_invalid_code(self) -> None:
        self.assertIsNone(parse_security_row({"f12": "ABC", "f14": "示例"}))

    def test_parse_security_row_ignores_placeholder_industry(self) -> None:
        row = parse_security_row({"f12": "600001", "f14": "示例", "f100": "-"})

        self.assertEqual(row["industry"], "")


if __name__ == "__main__":
    unittest.main()
