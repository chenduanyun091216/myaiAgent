import unittest

from models.manager.password_policy import validate_password


class PasswordPolicyTest(unittest.TestCase):
    def test_length_and_character_classes(self):
        self.assertIn('8', validate_password('Ab1!xyz', 'alice'))
        self.assertIn('64', validate_password('Ab1!' + 'x' * 61, 'alice'))
        self.assertIsNone(validate_password('Ab1!' * 16, 'alice'))
        self.assertIn('英文', validate_password('1234567!', 'alice'))
        self.assertIn('数字', validate_password('Abcdefg!', 'alice'))
        self.assertIn('符号', validate_password('Abcdefg1', 'alice'))
        self.assertIsNone(validate_password('Good!River82', 'alice'))
        self.assertIsNone(validate_password('khxf@2026', 'cdy'))

    def test_weak_and_context_passwords(self):
        self.assertIn('常见', validate_password('Password1!', 'alice'))
        self.assertIn('连续', validate_password('Abcd1234!', 'alice'))
        self.assertIn('重复', validate_password('Aaaa1111!', 'alice'))
        self.assertIn('用户名', validate_password('Alice!2026', 'alice'))
        self.assertIn('系统', validate_password('Jxai!2026', 'alice'))


if __name__ == '__main__':
    unittest.main()
