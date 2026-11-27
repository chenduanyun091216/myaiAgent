"""Publish or withdraw an announcement through the restricted release account.

Run from the project root with PYTHONPATH=. and the target deployment configuration.
"""
import argparse
import uuid

from sqlalchemy import func, insert, update
from sqlalchemy.exc import IntegrityError

from client.orm_client import ORMClient
from models.wichat.entities import AbaoAnnouncement
from models.wichat.inbox import announcement_detail_path


def main():
    parser = argparse.ArgumentParser(description='发布或撤销 A宝站内公告')
    commands = parser.add_subparsers(dest='command', required=True)
    publish = commands.add_parser('publish')
    publish.add_argument('version')
    publish.add_argument('title')
    publish.add_argument('summary')
    publish.add_argument('--detail-path', help='站内 Manager 详情路径')
    publish.add_argument('--user', help='仅向指定账号发布。省略时对全部已审批账号可见。')
    withdraw = commands.add_parser('withdraw')
    withdraw.add_argument('version')
    args = parser.parse_args()
    if not args.version.strip() or len(args.version) > 80:
        parser.error('发布版本须为 1 至 80 字符')

    db = ORMClient()
    try:
        with db.transaction():
            if args.command == 'withdraw':
                changed = db.execute_update(update(AbaoAnnouncement).where(
                    AbaoAnnouncement.version == args.version, AbaoAnnouncement.withdrawn_at.is_(None),
                ).values(withdrawn_at=func.current_timestamp()))
                outcome = '已撤销' if changed else '没有待撤销的公告'
            else:
                if not args.title.strip() or len(args.title) > 200 or not args.summary.strip() or len(args.summary) > 4000:
                    parser.error('标题须为 1 至 200 字符，摘要须为 1 至 4000 字符')
                if args.user is not None and (not args.user.strip() or len(args.user) > 64):
                    parser.error('受众账号须为 1 至 64 字符')
                if args.detail_path is not None and (len(args.detail_path) > 500 or not announcement_detail_path(args.detail_path)):
                    parser.error('详情须为 /myai/manager/ 下的站内路径')
                db.execute_update(insert(AbaoAnnouncement).values(
                    id=uuid.uuid4().hex, version=args.version, title=args.title, summary=args.summary, detail_path=args.detail_path,
                    audience=f'user:{args.user}' if args.user else 'all', published_at=func.current_timestamp(),
                ))
                outcome = '已发布'
    except IntegrityError:
        parser.exit(1, '发布失败，请检查版本是否已存在。\n')
    print(outcome)


if __name__ == '__main__':
    main()
