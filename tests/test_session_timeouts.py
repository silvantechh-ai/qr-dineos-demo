import unittest
from unittest.mock import patch

from app.services.session import _role_timeouts


class RoleSessionTimeoutTests(unittest.TestCase):
    def test_each_role_uses_its_own_idle_and_absolute_limits(self):
        overrides = {
            "ADMIN_IDLE_MINUTES": 21,
            "ADMIN_ABSOLUTE_HOURS": 7,
            "KITCHEN_IDLE_MINUTES": 81,
            "KITCHEN_ABSOLUTE_HOURS": 11,
            "CASHIER_IDLE_MINUTES": 31,
            "CASHIER_ABSOLUTE_HOURS": 6,
            "WAITER_IDLE_MINUTES": 46,
            "WAITER_ABSOLUTE_HOURS": 9,
        }
        with patch.multiple("app.services.session.settings", **overrides):
            self.assertEqual(_role_timeouts("admin"), (21 * 60, 7 * 3600))
            self.assertEqual(_role_timeouts("kitchen"), (81 * 60, 11 * 3600))
            self.assertEqual(_role_timeouts("cashier"), (31 * 60, 6 * 3600))
            self.assertEqual(_role_timeouts("waiter"), (46 * 60, 9 * 3600))

    def test_unknown_role_uses_safe_admin_defaults(self):
        with patch.multiple(
            "app.services.session.settings",
            ADMIN_IDLE_MINUTES=25,
            ADMIN_ABSOLUTE_HOURS=5,
        ):
            self.assertEqual(_role_timeouts("unknown"), (25 * 60, 5 * 3600))

    def test_timeout_values_are_clamped_to_positive_minimums(self):
        with patch.multiple(
            "app.services.session.settings",
            WAITER_IDLE_MINUTES=0,
            WAITER_ABSOLUTE_HOURS=-1,
        ):
            self.assertEqual(_role_timeouts("waiter"), (60, 3600))


if __name__ == "__main__":
    unittest.main()
