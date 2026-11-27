import unittest
from common_tools.service import CommonToolsError
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from models.storage.database import BusinessDatabase
from models.manager.settings import RuntimeSetting
from models.sql2api.repository import Repository, Conflict
from models.sql2api.service import Service, NotFound, Forbidden
from models.sql2api.sql import prepare


class SqlTest(unittest.TestCase):
    def test_driver_binding_and_duplicate_parameters(self):
        values = {'id': "a' OR 1=1 --"}
        names, sql, params = prepare('SELECT ${id} AS x, ${id} AS y', 'mysql', values)
        self.assertEqual(names, ['id'])
        self.assertNotIn(values['id'], sql)
        self.assertEqual(params, {'s2a_0': values['id'], 's2a_1': values['id']})
        self.assertIn('%(s2a_0)s', sql)
        self.assertIn(':s2a_0', prepare('SELECT ${id} FROM dual', 'oracle', values)[1])

    def test_placeholder_lookalike_in_literal_is_not_substituted(self):
        _, sql, params = prepare("SELECT ':s2a_0' AS literal_value, ${id} AS id", 'mysql', {'id': 42})
        self.assertIn("':s2a_0'", sql)
        self.assertEqual(sql.count('%(s2a_0)s'), 1)
        with self.assertRaises(ValueError): prepare('SELECT :s2a_0, ${id}', 'mysql')

    def test_comments_are_ignored_and_quoted_parameter_values_are_bound(self):
        names, sql, params = prepare('SELECT ${id} AS id -- ${comment}\n/* ${block_comment} */', 'mysql', {'id': 7})
        self.assertEqual(names, ['id'])
        self.assertEqual(params, {'s2a_0': 7})
        names, _, params = prepare('SELECT 1 /* ${comment} */ -- ${line_comment}\n', 'mysql', {})
        self.assertEqual(names, [])
        self.assertEqual(params, {})
        names, sql, params = prepare("SELECT '${literal}' AS value /* ${comment} */", 'mysql', {'literal': 9})
        self.assertEqual(names, ['literal'])
        self.assertNotIn("'", sql)
        self.assertEqual(params, {'s2a_0': 9})
        self.assertIn('%(s2a_0)s', sql)
        names, sql, _ = prepare("SELECT '${literal}' AS value FROM dual", 'oracle')
        self.assertEqual(names, ['literal'])
        self.assertIn(':s2a_0', sql)
        names, sql, params = prepare("SELECT 'prefix ${literal} suffix' AS value", 'mysql', {'literal': 9})
        self.assertEqual(names, ['literal'])
        self.assertIn("CONCAT('prefix ', %(s2a_0)s, ' suffix')", sql)
        self.assertEqual(params, {'s2a_0': 9})
        names, sql, params = prepare("SELECT 'prefix ${literal} suffix' AS value FROM dual", 'oracle', {'literal': 9})
        self.assertEqual(names, ['literal'])
        self.assertIn("'prefix ' || :s2a_0 || ' suffix'", sql)
        self.assertEqual(params, {'s2a_0': 9})

    def test_read_only_and_template_rejections(self):
        cases = ['DELETE FROM x', 'WITH a AS (SELECT 1) DELETE FROM x', 'SELECT 1; SELECT 2',
                 'SELECT * INTO OUTFILE "/tmp/output" FROM x', 'SELECT * FROM x FOR UPDATE',
                 'SELECT SLEEP(10)', 'SELECT custom_function() FROM dual', 'SELECT * FROM ${table}',
                 'SELECT ${bad-name}',
                 'SELECT @x := 1', 'SELECT 1 INTO @x']
        for sql in cases:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                prepare(sql, 'mysql')

    def test_values_missing_extra_and_nonscalar(self):
        for values in ({}, {'id': 1, 'extra': 2}, {'id': []}):
            with self.assertRaises(ValueError):
                prepare('SELECT ${id}', 'mysql', values)

    def test_cte_and_percent_literals(self):
        with self.assertRaisesRegex(CommonToolsError, 'MySQL 5.7 不支持 CTE'):
            prepare('WITH x AS (SELECT ${id} AS id) SELECT * FROM x', 'mysql')
        self.assertEqual(prepare('SELECT * FROM (SELECT ${id} AS id) x', 'mysql')[0], ['id'])
        self.assertIn("'10%%'", prepare("SELECT '10%' AS value", 'mysql', {})[1])


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        RuntimeSetting.__table__.create(self.engine)
        self.repo = Repository(BusinessDatabase(self.engine))
        self.calls = []
        def execute(db, sql, params):
            self.calls.append((db, sql, params))
            return {'columns': [{'name': 'id', 'type': 'number', 'description': ''}], 'rows': [{'id': 1}], 'row_count': 1}
        self.service = Service(self.repo, execute)
        self.user = {'username': 'alice', 'is_admin': False}
        self.revision = 0
        self.mutate('create-folder', name='Test', prefix='lwzd')
        self.folder = self.snapshot['folders'][0]['id']
        self.mutate('create-api', folder_id=self.folder)
        self.item = self.snapshot['folders'][0]['apis'][0]['id']
        self.definition = {'name': 'Query', 'method': 'POST', 'path': '/list', 'db': 'mysql',
                           'sql': 'SELECT ${id} AS id', 'params': {'id': {'description': '编号', 'value': 'secret-test'}},
                           'outputs': [{'name': 'id', 'description': '输出编号'}]}

    def tearDown(self):
        self.engine.dispose()

    def mutate(self, action, **payload):
        self.snapshot = self.service.change(self.user, {'action': action, 'revision': self.revision, **payload})
        self.revision = self.snapshot['revision']

    def save(self, action='save', **changes):
        self.definition.update(changes)
        self.mutate(action, folder_id=self.folder, api_id=self.item, definition=self.definition)

    def test_save_persists_but_is_not_published_and_never_stores_test_values(self):
        self.save()
        item = self.service.list(self.user)['folders'][0]['apis'][0]
        self.assertEqual(item['params'], {'id': {'description': '编号'}})
        with self.assertRaises(NotFound):
            self.service.invoke('lwzd', 'list', 'POST', {'id': 1})

    def test_change_accepts_a_quoted_parameter_as_a_bound_value(self):
        self.save(sql="SELECT '${id}' AS id")
        result = self.service.trial(self.user, {'folder_id': self.folder, 'api_id': self.item,
                                                'definition': self.definition, 'values': {'id': 7}})
        self.assertEqual(result['rows'], [{'id': 1}])
        self.assertNotIn("'${id}'", self.calls[-1][1])
        self.assertIn('%(s2a_0)s', self.calls[-1][1])
        self.assertEqual(self.calls[-1][2], {'s2a_0': 7})

    def test_publication_snapshot_method_path_and_unpublish(self):
        self.save('publish')
        self.save(sql='SELECT ${id} + 1 AS id', path='/next')
        result = self.service.invoke('lwzd', 'list', 'POST', {'id': 1})
        self.assertNotIn('+ 1', self.calls[-1][1])
        self.assertEqual(result['columns'][0]['description'], '输出编号')
        with self.assertRaises(NotFound): self.service.invoke('lwzd', 'list', 'GET', {'id': 1})
        self.mutate('unpublish', folder_id=self.folder, api_id=self.item)
        with self.assertRaises(NotFound): self.service.invoke('lwzd', 'list', 'POST', {'id': 1})

    def test_nonempty_folder_and_published_api_delete_prevention(self):
        with self.assertRaises(ValueError): self.mutate('delete-folder', folder_id=self.folder)
        self.save('publish')
        with self.assertRaises(ValueError): self.mutate('delete-api', folder_id=self.folder, api_id=self.item)
        self.mutate('unpublish', folder_id=self.folder, api_id=self.item)
        self.mutate('delete-api', folder_id=self.folder, api_id=self.item)
        self.mutate('delete-folder', folder_id=self.folder)
        self.assertEqual(self.snapshot['folders'], [])

    def test_ownership_and_conflicts(self):
        bob = {'username': 'bob', 'is_admin': False}
        visible = self.service.list(bob)['folders']
        self.assertEqual([folder['id'] for folder in visible], [self.folder])
        self.assertEqual(visible[0]['apis'][0]['id'], self.item)
        with self.assertRaises(Forbidden):
            self.service.change(bob, {'action': 'create-api', 'folder_id': self.folder, 'revision': self.revision})
        for action in ('save', 'publish', 'unpublish', 'delete-api', 'delete-folder'):
            with self.subTest(action=action), self.assertRaises(Forbidden):
                self.service.change(bob, {'action': action, 'folder_id': self.folder, 'api_id': self.item,
                                          'revision': self.revision, 'definition': self.definition})
        result = self.service.trial(bob, {'folder_id': self.folder, 'api_id': self.item,
                                         'definition': self.definition, 'values': {'id': 1}})
        self.assertEqual(result['rows'], [{'id': 1}])
        with self.assertRaises(Conflict):
            self.service.change(self.user, {'action': 'create-api', 'folder_id': self.folder, 'revision': 0})
        self.assertEqual(len(self.service.list(self.user)['folders'][0]['apis']), 1)

    def test_prefix_and_route_collision(self):
        with self.assertRaises(ValueError): self.mutate('create-folder', name='Other', prefix='LWZD')
        with self.assertRaises(ValueError):
            self.service.change(self.user, {'action': 'create-folder', 'revision': self.revision, 'name': 'Reserved', 'prefix': 'manager'}, {'manager'})
        self.save('publish')
        self.mutate('create-api', folder_id=self.folder)
        other = self.snapshot['folders'][0]['apis'][1]['id']
        with self.assertRaises(ValueError):
            self.mutate('save', folder_id=self.folder, api_id=other, definition=self.definition)

    def test_trial_uses_unsaved_sql_and_does_not_publish(self):
        result = self.service.trial(self.user, {'folder_id': self.folder, 'api_id': self.item,
                                                'definition': self.definition, 'values': {'id': 1}})
        self.assertEqual(result['rows'], [{'id': 1}])
        self.assertEqual(self.service.list(self.user)['folders'][0]['apis'][0]['sql'], '')
