import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from openpyxl import load_workbook
from werkzeug.security import generate_password_hash
from app import create_app
from database import db
from services.recognition import match
from services.training import add_sample, model_path, train


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(dict(TESTING=True, DATA_ROOT=self.root, DEMO=False))
        self.client = self.app.test_client()
        with self.app.app_context():
            db().execute('INSERT INTO admins(username,password_hash) VALUES(?,?)', ('admin',generate_password_hash('test credential')))
        self.client.get('/login')
        self.refresh_token()
        self.client.post('/login',data=dict(username='admin',password='test credential',csrf=self.token))
        self.client.get('/')
        self.refresh_token()
        self.profile = dict(name='Test Student',roll='FT01',department='Design',semester=2,email='test@example.invalid')

    def refresh_token(self):
        with self.client.session_transaction() as session:
            self.token = session['csrf']
        self.headers = {'X-CSRF-Token':self.token}

    def post(self, path, data):
        return self.client.post('/api/'+path,json=data,headers=self.headers)

    def enroll(self, consent=False):
        return self.post('students',self.profile | {'consent':consent}).json['id']

    def test_auth_csrf_logout(self):
        self.assertEqual(self.app.test_client().get('/api/students').status_code,401)
        self.assertEqual(self.client.post('/api/students',json=self.profile).status_code,403)
        self.client.post('/logout',headers=self.headers)
        self.assertEqual(self.client.get('/api/dashboard').status_code,401)

    def test_registration_validation_and_duplicate(self):
        self.enroll()
        self.assertEqual(self.post('students',self.profile).status_code,409)
        self.assertEqual(self.post('students',self.profile | {'semester':15}).status_code,400)
        self.assertEqual(self.post('students',self.profile | {'consent':'yes','roll':'FT02'}).status_code,400)
        self.assertEqual(len(self.client.get('/api/students').json),1)

    def test_class_attendance_and_arrivals(self):
        sid = self.enroll()
        class_ids = [self.post('classes', {'name':name,'start_time':'09:00'}).json['id']
                     for name in ['Math','Physics']]
        for cid, stamp, status in zip(class_ids,['09:00','09:01'],['On time','Late']):
            data = dict(student_id=sid, class_id=cid, time=stamp)
            result = self.post('attendance', data)
            self.assertEqual(result.status_code, 201)
            self.assertEqual(result.json['arrival'], status)
            again = self.post('attendance', data | {'time':'10:00'})
            self.assertEqual(again.json, dict(recorded=False,arrival=status))
        self.assertEqual(self.client.get('/api/dashboard').json['present'], 1)
        self.assertEqual(self.client.get('/api/students').json[0]['rate'], 100)
        self.assertEqual(self.client.get('/api/attendance?arrival=Late').json[0]['class_name'], 'Physics')
        report = self.client.get('/api/reports/csv?class_id='+str(class_ids[1])).data
        self.assertIn(b'Physics',report)
        self.assertNotIn(b'Math',report)

    def test_import_formats_and_atomicity(self):
        from openpyxl import Workbook
        def upload(data,name):
            return self.client.post('/api/students/import',data={'file':(io.BytesIO(data),name)},headers=self.headers)
        header = 'name,roll,department,semester,email'
        row = 'Ada,001,Design,2,ada@example.invalid'
        invalid = (header+'\n'+row+'\n'+row).encode()
        self.assertEqual(upload(invalid,'invalid.csv').status_code,400)
        self.assertEqual(self.client.get('/api/students').json,[])
        self.assertEqual(upload((header+'\n'+row).encode(),'valid.csv').json['imported'],1)
        book=Workbook()
        book.active.append(header.split(','))
        book.active.append(['Bob','002','Design',2,'bob@example.invalid'])
        buffer=io.BytesIO()
        book.save(buffer)
        self.assertEqual(upload(buffer.getvalue(),'valid.xlsx').status_code,201)
        records=self.client.get('/api/students').json
        self.assertEqual([r['roll'] for r in records],['001','002'])
        self.assertFalse(any(r['consent'] for r in records))

    def test_legacy_checkin_migration(self):
        from database import initialize
        sid=self.enroll()
        with self.app.app_context():
            db().execute('DROP TABLE attendance')
            db().execute('CREATE TABLE attendance(id INTEGER PRIMARY KEY,student_id INTEGER,day TEXT,time TEXT,method TEXT,UNIQUE(student_id,day))')
            db().execute("INSERT INTO attendance VALUES(42,?,?,?,?)",(sid,date.today().isoformat(),'09:01:12','Manual'))
            initialize()
            initialize()
            row = db().execute('SELECT * FROM attendance').fetchone()
            self.assertEqual((row['id'],row['time'],row['class_id'],row['arrival']),(42,'09:01:12',1,'Unscheduled'))
            self.assertEqual(db().execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_missing_and_individual_history(self):
        first = self.enroll()
        other = self.post('students', self.profile | {'roll':'OTHER'}).json['id']
        self.assertEqual(len(self.client.get('/api/attendance/missing').json), 2)
        cid = self.post('classes', {'name':'Lab','start_time':'08:00'}).json['id']
        for class_id in [1,cid]:
            self.post('attendance', {'student_id':first,'class_id':class_id})
        self.assertEqual([r['roll'] for r in self.client.get('/api/attendance/missing').json], ['OTHER'])
        self.assertEqual(len(self.client.get(f'/api/attendance?student_id={first}').json), 2)
        self.assertEqual(self.client.get(f'/api/attendance?student_id={other}').json, [])
        self.assertEqual(self.client.get('/api/attendance/missing?date=2001-01-01').json, [])
        self.assertEqual(self.client.get('/api/attendance/missing?date=invalid').status_code, 400)

    def test_student_profile(self):
        data = self.profile | dict(section='A', program='BSc', academic_year='2026–27',
                                   phone='+91 90000 00000', birth_date='2005-01-01',
                                   address='Example Road', guardian_name='Example Guardian', guardian_phone='9000000001')
        result = self.post('students', data)
        self.assertEqual(result.status_code, 201)
        url = '/api/students/' + str(result.json['id'])
        changed = self.client.patch(url, json={'section':'B'}, headers=self.headers)
        self.assertEqual(changed.json['phone'], data['phone'])
        self.assertEqual(changed.json['section'], 'B')
        self.assertEqual(self.client.patch(url,json={'birth_date':'2999-01-01'},headers=self.headers).status_code, 400)
        self.assertEqual(self.client.patch(url,json={'phone':'abc'},headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get('/api/students').json[0]['guardian_name'], 'Example Guardian')
        self.client.delete(url,headers=self.headers)
        with self.app.app_context():
            self.assertEqual(db().execute('SELECT count(*) FROM student_profiles').fetchone()[0], 0)

    def test_long_password(self):
        password = 'X' * 2048 + '!'
        data = dict(current='test credential', new=password, confirmation=password)
        self.assertEqual(self.post('account/password', data).status_code, 204)

    def test_change_password(self):
        password = 'Abcd!'
        data = dict(current='test credential', new=password, confirmation=password)
        self.assertEqual(self.post('account/password', data | {'new':'Abcde','confirmation':'Abcde'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'new':'aBcd!','confirmation':'aBcd!'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'current':'wrong'}).status_code, 403)
        self.assertEqual(self.post('account/password', data | {'confirmation':'different'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'new':'abc!','confirmation':'abc!'}).status_code, 400)
        self.assertEqual(self.post('account/password', data).status_code, 204)
        self.assertEqual(self.client.get('/api/dashboard').status_code, 401)
        self.client.get('/login')
        self.refresh_token()
        for candidate, expected in [('test credential',401), (password,302)]:
            result = self.client.post('/login', data=dict(username='admin', password=candidate, csrf=self.token))
            self.assertEqual(result.status_code, expected)

    def test_attendance_reports_and_correction(self):
        sid = self.enroll()
        self.assertEqual(self.post('attendance',{'student_id':sid}).status_code,201)
        self.assertFalse(self.post('attendance',{'student_id':sid}).json['recorded'])
        self.assertEqual(self.post('attendance',{'student_id':sid,'date':'1900-01-01'}).status_code,400)
        result = self.client.get('/api/attendance?department=Design&q=ft01&semester=2').json
        self.assertEqual(len(result),1)
        self.assertEqual(self.client.get('/api/dashboard').json['rate'],100)
        self.assertEqual(self.client.get('/api/students').json[0]['rate'],100)
        self.assertEqual(self.client.get('/api/attendance?q=unknown').json,[])
        self.assertIn(b'FT01',self.client.get('/api/reports/csv').data)
        book=load_workbook(io.BytesIO(self.client.get('/api/reports/xlsx').data))
        self.assertEqual(book.active['B2'].value,'FT01')
        self.client.delete('/api/attendance/'+str(result[0]['id']),headers=self.headers)
        self.assertEqual(self.client.get('/api/dashboard').json['absent'],1)

    def test_consent_and_frame_validation(self):
        sid=self.enroll()
        url=f'/api/students/{sid}/samples'
        self.assertEqual(self.client.post(url,data=b'jpg',headers=self.headers).status_code,403)
        self.client.patch(f'/api/students/{sid}',json={'consent':True},headers=self.headers)
        for frame in [b'broken',cv2.imencode('.jpg',np.zeros((200,200),np.uint8))[1].tobytes()]:
            self.assertEqual(self.client.post(url,data=frame,headers=self.headers).status_code,400)
        self.assertEqual(self.post('model/train',{}).status_code,409)

    def test_lbph_and_withdrawal(self):
        # Synthetic textures exercise the actual LBPH library without collecting faces.
        sid = self.enroll(True)
        rng=np.random.default_rng(17)
        texture=rng.integers(0,255,(128,128),dtype=np.uint8)
        with self.app.app_context():
            for i in range(5):
                add_sample(sid,np.roll(texture,i,axis=0))
            self.assertEqual(train()['samples'],5)
            self.assertEqual(match(texture)['id'],sid)
            self.app.config['THRESHOLD']=0.01
            self.assertIsNone(match(np.zeros_like(texture)))
        with patch('routes.api.face_crop',return_value=texture):
            self.assertTrue(self.client.post('/api/recognize',data=b'test',headers=self.headers).json['recorded'])
            self.assertFalse(self.client.post('/api/recognize',data=b'test',headers=self.headers).json['recorded'])
        self.client.patch(f'/api/students/{sid}',json={'consent':False},headers=self.headers)
        self.assertFalse((self.root/'dataset'/str(sid)).exists())
        with self.app.app_context():
            self.assertFalse(model_path().exists())
        self.client.delete(f'/api/students/{sid}',headers=self.headers)
        self.assertEqual(self.client.get('/api/attendance').json,[])

    def test_demo_is_read_only_and_isolated(self):
        self.enroll()
        app=create_app(dict(DATA_ROOT=self.root,DEMO=True,TESTING=True))
        client=app.test_client()
        self.assertEqual(client.get('/api/dashboard').json['total'],24)
        self.assertEqual(client.post('/api/model/train').status_code,403)
        self.assertEqual(len(self.client.get('/api/students').json),1)
        app.extensions['demo_dir'].cleanup()


if __name__=='__main__':
    unittest.main()
