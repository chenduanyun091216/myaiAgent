"""Initialize an installation and optionally create its first administrator."""

import argparse
from getpass import getpass

from models.database_init import init_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema-only', action='store_true', help='仅初始化系统表')
    args = parser.parse_args()
    first_admin = None
    if not args.schema_only:
        username = input('首位管理员用户名：').strip()
        password = getpass('初始密码：')
        if password != getpass('再次输入初始密码：'):
            parser.error('两次密码不一致')
        first_admin = (username, password)
    try:
        init_database(first_admin=first_admin)
    except (RuntimeError, ValueError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
