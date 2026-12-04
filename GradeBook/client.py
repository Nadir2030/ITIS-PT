import requests
from uuid import uuid4
from datetime import date

base = 'http://127.0.0.1:5000'
s = requests.Session()
name = 'test_' + uuid4().hex[:8]
assert s.post(base+'/register', data={'username':name,'password':'test123'}, allow_redirects=False).status_code == 302
assert s.post(base+'/login', data={'username':name,'password':'test123'}, allow_redirects=False).status_code == 302
subjects = s.get(base+'/api/subjects').json()
data = {'subject_id':subjects[0]['id'],'value':5,'date':date.today().isoformat(),'comment':'Тест'}
r = s.post(base+'/api/grades',json=data)
assert r.status_code == 201
url = base+'/api/grades/'+str(r.json()['id'])
assert s.get(url).status_code == 200
assert s.put(url,json={**data,'value':4}).status_code == 200
assert s.patch(url,json={'value':3}).json()['value'] == 3
assert s.patch(url,json={'value':9}).status_code == 400
assert s.delete(url).status_code == 200
assert s.get(url).status_code == 404
print('Проверки CRUD пройдены')
