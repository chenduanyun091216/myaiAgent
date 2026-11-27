from datetime import date
from unittest import TestCase

from models.manager.entities import User
from models.manager.user_extend import employee_details, validate_details
from test.storage.support import isolated_storage


class EmployeeDetailsTest(TestCase):
    def test_individual_employee_details_can_be_updated_and_read(self):
        with isolated_storage() as (database, _):
            with database.transaction() as session:
                session.add(User(id=10, username='alice', password_hash='fixture', status='approved'))
            with database.transaction() as session:
                values = validate_details({'birth_date': '2000-02-29', 'department': '研发'})
                employee_details(session, 'alice', values, 'admin', expected_user_id=10)
            with database.transaction() as session:
                details = employee_details(session, 'alice')
                self.assertEqual(details['birth_date'], date(2000, 2, 29))
                self.assertEqual(details['department'], '研发')
