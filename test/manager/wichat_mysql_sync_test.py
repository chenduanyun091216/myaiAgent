"""Opt-in MySQL concurrency check on a disposable, socket-only test instance."""
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.schema import CreateSchema
from client.orm_client import ORMClient
from models.storage.database import Base, BusinessDatabase
from models.wichat.entities import (ChatConversation, ChatFormerUser, ChatMember, ChatMessage, ChatFavorite,
                                    ChatHidden, ChatAttachment, ChatSyncClock, ChatSyncEvent)
from models.files.entities import StoredFile
from models.manager.entities import User
from models.wichat.service import WiChatService
from models.wichat.sync import changes


@unittest.skipUnless(os.environ.get('WICHAT_TEST_MYSQL_SOCKET'), 'requires disposable socket-only MySQL')
class WiChatMySQLSyncTest(unittest.TestCase):
    def test_old_data_and_concurrent_commits(self):
        socket=os.environ['WICHAT_TEST_MYSQL_SOCKET']
        self.assertTrue(socket.startswith('/private/tmp/wichat-mysql-qa.'), 'never use a business database socket')
        admin=create_engine(URL.create('mysql+pymysql',username='root',query={'unix_socket':socket}))
        schema='wichat_sync_qa_'+uuid.uuid4().hex[:12]
        with admin.begin() as connection:connection.execute(CreateSchema(schema,if_not_exists=True))
        admin.dispose()
        engine=create_engine(URL.create('mysql+pymysql',username='root',database=schema,query={'unix_socket':socket}),pool_size=4,max_overflow=4)
        database=BusinessDatabase(engine)
        models=(User,StoredFile,ChatConversation,ChatFormerUser,ChatMember,ChatMessage,ChatFavorite,ChatHidden,ChatAttachment,ChatSyncClock,ChatSyncEvent)
        Base.metadata.create_all(engine,tables=[model.__table__ for model in models])
        chat=WiChatService(ORMClient(database))
        try:
            with database.transaction() as session:
                session.add_all([User(username=name,password_hash='isolated-fixture',status='approved') for name in ('alice','bob')])
                session.add(ChatConversation(id='old-group',kind='group',title='old',created_by='alice'))
                session.add_all([ChatMember(conversation_id='old-group',username=name) for name in ('alice','bob')])
                session.add_all([ChatMessage(id=i,conversation_id='old-group',sender='alice',client_id='old-'+str(i),body='old '+str(i)) for i in range(1,126)])
            before=chat.db.execute_query(select(ChatMessage.__table__).where(ChatMessage.id<=125).order_by(ChatMessage.id))
            with patch('models.wichat.sync.notify'):
                def send(i):return WiChatService(ORMClient(database)).send('old-group','bob','new '+str(i),'new-'+str(i))
                with ThreadPoolExecutor(max_workers=4) as workers:mids=list(workers.map(send,range(25)))
            self.assertEqual(len(set(mids)),25)
            self.assertEqual(chat.db.execute_query(select(ChatMessage.__table__).where(ChatMessage.id<=125).order_by(ChatMessage.id)),before)
            events=changes(chat.db,'alice',0)
            self.assertEqual(len(events['events']),25)
            self.assertEqual([int(event['revision']) for event in events['events']],list(range(1,26)))
            self.assertEqual(sorted(event['message_ids'][0] for event in events['events']),sorted(mids))
            self.assertEqual([row['id'] for row in chat.messages('old-group','alice',limit=100,after=125)],sorted(mids))
            with patch('models.wichat.sync.notify'):
                alice_message=chat.send('old-group','alice','to bob','alice-to-bob')
            self.assertEqual([row['id'] for row in chat.messages('old-group','bob',limit=100,after=max(mids))],[alice_message])
            self.assertEqual(changes(chat.db,'bob',25)['events'][0]['message_ids'],[alice_message])
            cutoff=alice_message
            def exchange(i):
                sender='alice' if i%2==0 else 'bob'
                message_id=WiChatService(ORMClient(database)).send('old-group',sender,'exchange '+str(i),'exchange-'+str(i))
                return i,sender,message_id
            with patch('models.wichat.sync.notify'):
                with ThreadPoolExecutor(max_workers=4) as workers:sent=list(workers.map(exchange,range(100)))
            self.assertEqual(len(sent),100)
            self.assertEqual(len({message_id for _,_,message_id in sent}),100)
            expected={message_id:(sender,'exchange '+str(i)) for i,sender,message_id in sent}
            for username in ('alice','bob'):
                history=chat.messages('old-group',username,limit=100,after=cutoff)
                self.assertEqual(len(history),100)
                self.assertEqual({row['id']:(row['sender'],row['body']) for row in history},expected)
                events=changes(chat.db,username,26)
                self.assertEqual(len(events['events']),100)
                self.assertEqual({event['message_ids'][0] for event in events['events']},set(expected))
        finally:engine.dispose()

if __name__=='__main__':unittest.main()
