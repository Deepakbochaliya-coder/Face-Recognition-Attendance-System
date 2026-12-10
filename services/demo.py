from datetime import date, timedelta
from database import write


def seed():
    names = ['Aanya Mehta','Dev Kapoor','Ira Shah','Kabir Roy','Maya Rao','Neel Joshi','Riya Das','Vihaan Sen',
             'Ada Grey','Ben Stone','Cara Reed','Drew West','Eli Park','Faye Hall','Gus Ford','Hope Dale',
             'Ian Lake','June Bell','Kai Lane','Lia Moon','Max Cole','Nia Page','Omar Vale','Pia Bloom']
    today = date.today()
    with write() as conn:
        conn.execute("INSERT INTO classes(id,name,start_time) VALUES(2,'Data Structures','09:15')")
        for i,name in enumerate(names, start=1):
            conn.execute('INSERT INTO students VALUES(?,?,?,?,?,?,?)',
                         (i,name,f'FT-{1000+i}', ['Computer Science','Design','Electronics'][i%3],
                          1+i%6,f'demo{i}@example.invalid',(today-timedelta(days=170)).isoformat()))
            conn.execute('INSERT INTO consent(student_id,granted,changed) VALUES(?,0,?)',(i,today.isoformat()))
            for offset in range(165):
                d = today-timedelta(days=offset)
                if (offset and d.weekday() >= 5) or (i+offset*7)%24 < 3+offset%5:
                    continue
                conn.execute('INSERT INTO attendance(student_id,day,time,method,class_id,arrival) VALUES(?,?,?,?,?,?)',
                             (i,d.isoformat(),f'09:{i:02}:00','Manual' if i%5==0 else 'Face scan',2,'Late' if i>15 else 'On time'))
