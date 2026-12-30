import sys,os,io,time,secrets,sqlite3,hashlib,hmac,json,csv,threading,webbrowser,re,ipaddress,zipfile,math
from pathlib import Path
from datetime import datetime,timedelta,timezone
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from http.cookies import SimpleCookie
from contextlib import closing
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parent
if os.getenv('SKIP_VENDOR_LIB')!='1' and (ROOT/'lib').is_dir():
 sys.path.insert(0,str(ROOT/'lib'))
import qrcode,openpyxl
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.utils import get_column_letter
from PIL import Image,ImageDraw,ImageFont
demo='--demo' in sys.argv
host=os.getenv('HOST','127.0.0.1')
port=int(os.getenv('PORT', '8726' if demo else '8727'))
_env_data=os.getenv('ABH_DATA')
if _env_data:data=Path(_env_data)
elif os.getenv('LOCALAPPDATA'):data=Path(os.environ['LOCALAPPDATA'])/'Abhinava26'
else:data=ROOT/'data'
data.mkdir(parents=True,exist_ok=True)
THROTTLE_AI_PER_MIN=int(os.getenv('THROTTLE_AI_PER_MIN','10'))
THROTTLE_ACCT_PER_5MIN=int(os.getenv('THROTTLE_ACCT_PER_5MIN','30'))
THROTTLE_IP_PER_MIN=int(os.getenv('THROTTLE_IP_PER_MIN','50'))
db=data/('practice.sqlite' if demo else 'event.sqlite')
IST=timezone(timedelta(hours=5,minutes=30))
MAX_ROUNDS=50
DEFAULT_SLOTS=[]
for _day,_pairs in [(28,[(800,1000),(1320,1420)]),(29,[(800,1000),(1320,1420)]),(30,[(800,1000),(1400,1500),(2100,2230)])]:
 for _pair in _pairs:
  DEFAULT_SLOTS.append([int(datetime(2026,12,_day,t//100,t%100,tzinfo=IST).timestamp()) for t in _pair])
slots=list(DEFAULT_SLOTS)
def get_rounds(c):
 rows=c.execute('select r,label,start_ts,end_ts from attendance_rounds order by r').fetchall()
 if not rows:
  return list(DEFAULT_SLOTS),[dict(r=i,label='',start=a,end=b,custom=False) for i,(a,b) in enumerate(DEFAULT_SLOTS,1)]
 dyn_slots=[[x['start_ts'],x['end_ts']] for x in rows]
 meta=[dict(r=x['r'],label=x['label'] or '',start=x['start_ts'],end=x['end_ts'],custom=bool(x['r']>len(DEFAULT_SLOTS))) for x in rows]
 return dyn_slots,meta
def current(now,dyn_slots=None):
 use_slots=slots if dyn_slots is None else dyn_slots
 return next((i for i,(x,y) in enumerate(use_slots,1) if x<=now<y),0)
def parse_ist_dt(date_str,time_str):
 require(isinstance(date_str,str) and isinstance(time_str,str),'Enter valid date and time values')
 ds=date_str.strip();ts=time_str.strip()
 require(re.fullmatch(r'\d{4}-\d{2}-\d{2}',ds),'Use YYYY-MM-DD date format')
 require(re.fullmatch(r'\d{2}:\d{2}',ts),'Use HH:MM 24-hour time format')
 try:
  dt=datetime(int(ds[0:4]),int(ds[5:7]),int(ds[8:10]),int(ts[0:2]),int(ts[3:5]),tzinfo=IST)
 except ValueError:
  raise ValueError('Invalid date or time')
 return int(dt.timestamp())
def ensure_pass(c,uid,r):
 if c.execute('select 1 from passes where uid=? and r=?',(uid,r)).fetchone():return False
 for _ in range(50):
  code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))
  if c.execute('insert or ignore into passes values(?,?,?)',(uid,r,code)).rowcount:return True
 raise ValueError('Could not generate unique check-in code')
def connect():
 c=sqlite3.connect(db,timeout=15);c.row_factory=sqlite3.Row
 c.execute('pragma busy_timeout=15000')
 return c
EMAIL_RE=re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
def log_auth(c,email,role,action,ip,ok):
 c.execute('insert into auth_log(stamp,email,role,action,ip,ok) values(?,?,?,?,?,?)',(int(time.time()),email,role,action,ip,int(bool(ok))))
def check_throttle(c,email,ip,now):
 c.execute('delete from login_attempts where stamp<=?',(now-300,))
 ai=c.execute('select count(*) from login_attempts where key=? and stamp>?',(f'ai|{email}|{ip}',now-60)).fetchone()[0]
 require(ai<THROTTLE_AI_PER_MIN,'Wait one minute before retrying')
 acct=c.execute('select count(*) from login_attempts where key=? and stamp>?',(f'a|{email}',now-300)).fetchone()[0]
 require(acct<THROTTLE_ACCT_PER_5MIN,'Too many failed attempts. Wait five minutes before retrying')
 net=c.execute('select count(*) from login_attempts where key=? and stamp>?',(f'i|{ip}',now-60)).fetchone()[0]
 require(net<THROTTLE_IP_PER_MIN,'Too many failed attempts from this network. Wait one minute before retrying')
def record_attempt(c,email,ip,now):
 c.executemany('insert into login_attempts(key,stamp) values(?,?)',[(f'ai|{email}|{ip}',now),(f'a|{email}',now),(f'i|{ip}',now)])
def clear_attempts(c,email,ip):
 c.execute('delete from login_attempts where key=?',(f'ai|{email}|{ip}',))
def hash_token(token):
 return hashlib.sha256(token.encode()).hexdigest()
def mask_email(email):
 s=str(email or '').strip()
 if '@' not in s:return '•••'
 local,dom=s.split('@',1)
 dparts=dom.split('.')
 ml=(local[0]+'•••') if len(local)>1 else '•••'
 md=(dparts[0][0]+'•••') if dparts[0] else '•••'
 ext='.'+dparts[-1] if len(dparts)>1 else ''
 return f'{ml}@{md}{ext}'
def mask_name(name):
 parts=str(name or '').strip().split()
 out=[]
 for p in parts:
  out.append((p[0]+'•••') if len(p)>1 else p)
 return ' '.join(out) or '•••'
def mask_roll(roll):
 s=str(roll or '').strip()
 if not s:return '—'
 return (s[:2]+'•••'+s[-2:]) if len(s)>4 else (s[0]+'•••')
def team_alias(team,alias_key):
 tag=hmac.new(alias_key.encode(),str(team).encode(),hashlib.sha256).hexdigest()[:4].upper()
 return f'Team-{tag}'
def password(s,salt=None):
 salt=salt or secrets.token_hex(16)
 with hashlimit:return salt+':'+hashlib.scrypt(s.encode(),salt=salt.encode(),n=16384,r=8,p=1).hex()
def require(ok,msg='Access denied'):
 if not ok:raise ValueError(msg)
def add(c,role,email,name,team,pw):
 c.execute('insert into users(role,email,name,team,pw) values(?,?,?,?,?)',(role,email,name,team,password(pw)))
 uid=c.execute('select last_insert_rowid()').fetchone()[0]
 if role=='student':
  c.execute('delete from passes where uid=?',(uid,))
  round_ids=[x[0] for x in c.execute('select r from attendance_rounds order by r').fetchall()] or list(range(1,len(DEFAULT_SLOTS)+1))
  for r in round_ids:
   ensure_pass(c,uid,r)
 return uid
END=int(datetime(2026,12,31,12,tzinfo=IST).timestamp())
def available(now,cfg):
 return bool(cfg['released']) if demo else now>=END
def effective_round(now,cfg,dyn_slots=None):
 use_slots=slots if dyn_slots is None else dyn_slots
 if demo:
  pr=cfg['practice']
  return (pr if type(pr)==int and 0<=pr<=len(use_slots) else 0),'demo'
 mode=cfg['manual_mode'] if 'manual_mode' in cfg.keys() and cfg['manual_mode'] in ('auto','open','closed') else 'auto'
 mr=cfg['manual_round'] if 'manual_round' in cfg.keys() else 0
 if mode=='open' and type(mr)==int and 1<=mr<=len(use_slots):return mr,'open'
 if mode=='closed':return 0,'closed'
 return current(now,use_slots),'auto'
def init():
 with closing(connect()) as c,c:
  c.executescript('''pragma journal_mode=WAL;
  create table if not exists contacts(id integer primary key,label,phone);
  create table if not exists corrections(uid,r,was,originalstaff,present,admin,stamp,reason);
  create table if not exists users(id integer primary key,role,email unique,name,team,pw);
  create table if not exists passes(uid,r,code unique,primary key(uid,r));
  create table if not exists attendance(uid,r,stamp,staff,primary key(uid,r));
  create table if not exists sessions(token primary key,uid,expires);
  create table if not exists config(released,practice);
  create table if not exists login_attempts(id integer primary key,key text,stamp integer);
  create index if not exists idx_attempts_key_stamp on login_attempts(key,stamp);
  create table if not exists auth_log(id integer primary key,stamp integer,email text,role text,action text,ip text,ok integer);
  create table if not exists scores(team text,eval_r integer,score real,note text default '',admin text,stamp integer,primary key(team,eval_r));
  create table if not exists feedback(id integer primary key autoincrement,uid integer,name text,team text,rating integer,category text,message text,stamp integer);
  create table if not exists help_messages(id integer primary key autoincrement,uid integer,name text,team text,topic text,message text,status text default 'open',reply text default '',replied_by text,replied_stamp integer,stamp integer);
  create table if not exists attendance_rounds(r integer primary key,label text not null default '',start_ts integer not null,end_ts integer not null,created_by text default '',created_stamp integer default 0);
  insert into config(released,practice) select 0,1 where not exists(select 1 from config);''')
  for i,(a,b) in enumerate(DEFAULT_SLOTS,1):
   c.execute("insert or ignore into attendance_rounds(r,label,start_ts,end_ts,created_by,created_stamp) values(?,?,?,?,?,?)",(i,'',a,b,'system',0))
  cfg_cols=[col[1] for col in c.execute('pragma table_info(config)')]
  if 'manual_mode' not in cfg_cols:
   c.execute("alter table config add column manual_mode text default 'auto'")
  if 'manual_round' not in cfg_cols:
   c.execute("alter table config add column manual_round integer default 0")
  if 'leaderboard_visible' not in cfg_cols:
   c.execute("alter table config add column leaderboard_visible integer default 1")
  if 'alias_key' not in cfg_cols:
   c.execute("alter table config add column alias_key text")
  c.execute("update config set alias_key=? where alias_key is null or alias_key=''",(secrets.token_hex(32),))
  cols=[col[1] for col in c.execute('pragma table_info(users)')]
  if 'roll' not in cols:
   c.execute('alter table users add column roll text')
   c.execute('delete from sessions')
  if 'active' not in cols:
   c.execute('alter table users add column active integer default 1')
  c.execute('create unique index if not exists rolls on users(roll collate nocase)')
  if not c.execute("select 1 from sqlite_master where type='table' and name='team_login_enabled'").fetchone():
   if not c.in_transaction:c.execute('begin immediate')
   c.execute('create table team_login_enabled(version integer)')
   for item in c.execute("select id,team from users where role='student'").fetchall():
    c.execute('update users set pw=? where id=?',(password(item['team']),item['id']))
   c.execute("delete from sessions where uid in (select id from users where role='student')")
  if not c.execute('select 1 from users').fetchone():
   pw='preview26' if demo else secrets.token_urlsafe(14)
   add(c,'admin','admin@iste.local','ISTE Admin','',pw)
   if not demo:print('SAVE FIRST LOGIN NOW: admin@iste.local  ',pw,flush=True)
   if demo:
    add(c,'volunteer','scan@iste.local','ISTE Volunteer','','preview26')
    for name in ['Rahul','Priya','Arjun','Sneha']:add(c,'student',name.lower()+'@example.com',name,'Code Titans','Code Titans')
  elif '--reset-admin' in sys.argv and not demo:
   pw=secrets.token_urlsafe(14)
   idx=sys.argv.index('--reset-admin')
   target=sys.argv[idx+1].strip().lower() if idx+1<len(sys.argv) and not sys.argv[idx+1].startswith('--') else ''
   if target:
    updated=c.execute("update users set pw=?,active=1 where role='admin' and email=?",(password(pw),target)).rowcount
    require(updated,'Admin email not found')
    c.execute("delete from sessions where uid in (select id from users where role='admin' and email=?)",(target,))
    log_auth(c,target,'admin','reset_admin_cli','local',1)
   else:
    c.execute("update users set pw=?,active=1 where role='admin'",(password(pw),))
    c.execute('delete from sessions')
    log_auth(c,'*','admin','reset_admin_cli','local',1)
   print('New admin password:',pw)
  if demo:
   for i,name in enumerate(['rahul','priya','arjun','sneha'],1):
    c.execute("update users set roll=? where email=? and role='student' and roll is null",(f'DEMO00{i}',name+'@example.com'))
def _cert_font_path():
 candidates=[
  os.getenv('CERT_FONT',''),
  'C:/Windows/Fonts/georgiab.ttf',
  '/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf',
  '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf',
  '/usr/share/fonts/liberation/LiberationSerif-Bold.ttf',
 ]
 for p in candidates:
  if p and Path(p).is_file():return p
 return None
def certificate(u):
 im=Image.new('RGB',(2200,1550),'#fffaf0');d=ImageDraw.Draw(im)
 for margin,color,width in [(60,'#361717',14),(90,'#ae8342',4)]:d.rectangle((margin,margin,2200-margin,1550-margin),outline=color,width=width)
 font_path=_cert_font_path()
 def line(y,s,size,color='#361717'):
  s=str(s).replace('\r',' ').replace('\n',' ').strip()
  while True:
   f=ImageFont.truetype(font_path,size) if font_path else ImageFont.load_default()
   if not font_path or size<=12 or d.textlength(s,font=f)<1930:break
   size-=2
  d.text((1100,y),s,font=f,anchor='mm',fill=color)
 line(240,'ISTE    /    ABHINAVA 2K26',55,'#855622')
 line(445,'Certificate of Participation',115)
 line(620,'Presented to',46);line(765,u['name'],110,'#841609')
 line(940,'Team   •   '+u['team'],54)
 line(1060,'For participating in the ABHINAVA 2K26 Hackathon',53)
 line(1180,'28 – 31 December 2026',46)
 line(1340,('DEMO    /    ' if demo else '')+'ABH26-C-%04d'%u['id'],38)
 out=io.BytesIO();im.save(out,'PDF',resolution=180);return out.getvalue()
def roster(c,raw):
 if raw.startswith(b'PK'):
  try:sheet=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
  except (zipfile.BadZipFile,InvalidFileException,OSError,ValueError):raise ValueError('Invalid Excel (.xlsx) file')
  require(sheet.active.max_row is None or sheet.active.max_row<=1001,'Roster may contain at most 1,000 students')
  rows=sheet.active.values
 else:
  try:text=raw.decode('utf-8-sig')
  except UnicodeDecodeError:raise ValueError('CSV must be UTF-8 encoded')
  rows=csv.reader(io.StringIO(text))
 head=[str(k).strip().lower().replace('roll number','roll').replace('roll no.','roll').replace('roll no','roll') for k in next(rows,[])]
 head=[{'unstop email':'email','email (as per unstop)':'email','team name':'team'}.get(k,k) for k in head]
 require(all(head.count(k)==1 for k in ('name','email','team')),'Required columns: Name, Unstop Email, Team Name')
 result=[]
 for i,row in enumerate(rows,2):
  require(i<=1001,'Roster may contain at most 1,000 students')
  if not any(row):continue
  rec=dict(zip(head,row));name,roll,team,email=[str(rec.get(k) or '').strip() for k in ('name','roll','team','email')]
  roll=roll.upper() or None;email=email.lower()
  require(name and team and max(len(team),len(name))<=90,f'Check name and team in row {i}')
  require(len(email)<=254 and re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email),f'Check Unstop email in row {i}')
  require(not roll or len(roll)<=40,f'Check roll number in row {i}')
  require(not c.execute('select 1 from users where email=?',(email,)).fetchone(),f'Duplicate email in row {i}')
  if roll:
   require(not c.execute('select 1 from users where roll=?',(roll,)).fetchone(),f'Duplicate roll in row {i}')
  raw_pw=str(rec.get('password') or rec.get('passcode') or '')
  use_pw=raw_pw if raw_pw.strip() else team
  require(1<=len(use_pw)<=128,f'Check password length in row {i}')
  student_id=add(c,'student',email,name,team,use_pw)
  c.execute('update users set roll=? where id=?',(roll,student_id))
  result.append(student_id)
 require(result,'Empty roster')
 return len(result)
hashlimit=threading.BoundedSemaphore(4);lock=threading.Lock()
_DUMMY_PW=password(secrets.token_urlsafe(16))
STATIC_FILES={
 '/logo.png':('logo.png','image/png'),
 '/banner.png':('banner.png','image/png'),
 '/logo.webp':('logo.webp','image/webp'),
 '/banner.webp':('banner.webp','image/webp'),
 '/jsQR.js':('jsQR.js','application/javascript'),
}
_STATIC_CACHE={}
def _get_static(route):
 if route in _STATIC_CACHE:return _STATIC_CACHE[route]
 name,kind=STATIC_FILES[route]
 p=ROOT/name
 if not p.is_file():return None
 data_bytes=p.read_bytes()
 etag='"'+hashlib.sha256(data_bytes).hexdigest()[:16]+'"'
 _STATIC_CACHE[route]=(data_bytes,kind,etag)
 return _STATIC_CACHE[route]
class Handler(BaseHTTPRequestHandler):
 server_version=''
 sys_version=''
 def version_string(self):return ''
 def log_message(self,*args):pass
 def client_ip(self):
  if os.getenv('TRUST_PROXY')=='cloudflare':
   forwarded=self.headers.get('CF-Connecting-IP','').strip()
   try:return str(ipaddress.ip_address(forwarded))
   except ValueError:pass
  elif os.getenv('TRUST_PROXY')=='1':
   xff=self.headers.get('X-Forwarded-For','')
   if xff:
    candidate=xff.split(',')[0].strip()
    try:return str(ipaddress.ip_address(candidate))
    except ValueError:pass
  return self.client_address[0] if self.client_address else 'unknown'
 def send(self,body,kind='application/json',status=200,cookie=None,filename=None,cache='no-store',etag=None):
  if not isinstance(body,bytes):body=json.dumps(body).encode()
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control',cache)
  if etag:self.send_header('ETag',etag)
  self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY')
  self.send_header('Referrer-Policy','no-referrer')
  self.send_header('Permissions-Policy','camera=(self), microphone=(), geolocation=()')
  self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
  if os.getenv('HTTPS_ONLY')=='1':self.send_header('Strict-Transport-Security','max-age=31536000')
  if filename:self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
  if cookie=='expired':
   self.send_header('Set-Cookie',('practice' if demo else 'event')+'=expired; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly; SameSite=Strict; Path=/'+('; Secure' if os.getenv('HTTPS_ONLY')=='1' else ''))
  elif cookie:
   self.send_header('Set-Cookie',('practice' if demo else 'event')+'='+cookie+'; HttpOnly; SameSite=Strict; Path=/'+('; Secure' if os.getenv('HTTPS_ONLY')=='1' else ''))
  self.end_headers();self.wfile.write(body)
 def do_GET(self):
  path=urlparse(self.path).path
  if path=='/health':return self.send({'ok':True,'now':int(time.time())})
  if path in STATIC_FILES:
   entry=_get_static(path)
   if not entry:return self.send({},status=404)
   body,kind,etag=entry
   cache='public, max-age=86400, stale-while-revalidate=604800'
   if self.headers.get('If-None-Match')==etag:
    self.send_response(304);self.send_header('Cache-Control',cache);self.send_header('ETag',etag);self.end_headers();return
   return self.send(body,kind,cache=cache,etag=etag)
  if path=='/':
   return self.send((ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
  self.send({},status=404)
 def do_POST(self):
  try:
   require(self.headers.get('X-Portal')=='1')
   origin=self.headers.get('Origin')
   if origin:
    host=self.headers.get('Host','').lower()
    require(urlparse(origin).netloc.lower()==host,'Invalid request origin')
   size=int(self.headers.get('Content-Length',0));require(0<=size<=3000000,'File too large')
   raw=self.rfile.read(size)
   with closing(connect()) as c,c:
    self.api(c,raw)
  except ValueError as e:self.send({'error':str(e)},status=400)
  except Exception:
   import traceback;traceback.print_exc();self.send({'error':'Request failed. Check the file or server console.'},status=500)
 def api(self,c,raw):
  q=c.execute;op=self.path[1:];now=int(time.time());ip=self.client_ip()
  if op=='import':j={}
  else:
   try:j=json.loads(raw) if raw else {}
   except json.JSONDecodeError:raise ValueError('Invalid request body')
   require(isinstance(j,dict),'Invalid request body')
  cfg=q('select * from config').fetchone()
  dyn_slots,slot_meta=get_rounds(c)
  r,session_mode=effective_round(now,cfg,dyn_slots)
  manual_round=cfg['manual_round'] if 'manual_round' in cfg.keys() else 0
  token=SimpleCookie(self.headers.get('Cookie','')).get('practice' if demo else 'event')
  token=token.value if token else ''
  if op=='login':
   raw_email=j.get('email');raw_pw=j.get('pw');ltype=j.get('type')
   require(isinstance(raw_email,str) and isinstance(raw_pw,str) and ltype in ('student','staff'),'Check login type, email and password')
   email=raw_email.lower().strip()
   require(email and len(email)<=254 and raw_pw and len(raw_pw)<=128,'Enter a valid email and password')
   with lock:
    check_throttle(c,email,ip,now)
    u=q("select * from users where role='student' and email=?",(email,)).fetchone() if ltype=='student' else q("select * from users where role in ('volunteer','admin') and email=?",(email,)).fetchone()
    c.commit()
   # Always run scrypt even for unknown emails to prevent timing-based email enumeration
   pw_target=u['pw'] if u else _DUMMY_PW
   pw_ok=bool(hmac.compare_digest(password(raw_pw,pw_target.split(':')[0]),pw_target) and u)
   with lock:
    check_throttle(c,email,ip,now)
    if not pw_ok:
     record_attempt(c,email,ip,now)
     log_auth(c,email,u['role'] if u else ltype,'login',ip,0)
     c.commit()
     raise ValueError('Check login type, email and password')
    if not (u['active'] if u['active'] is not None else 1):
     log_auth(c,email,u['role'],'login_disabled',ip,0)
     c.commit()
     raise ValueError('This account has been disabled. Contact the admin.')
    clear_attempts(c,email,ip)
    token=secrets.token_urlsafe(32);q('delete from sessions where expires<=?',(now,));q('insert into sessions values(?,?,?)',(hash_token(token),u['id'],now+43200))
    log_auth(c,email,u['role'],'login',ip,1)
    c.commit()
   return self.send(dict(user=dict(id=u['id'],role=u['role'],name=u['name'],email=u['email'])),cookie=token)
  tok_hash=hash_token(token) if token else ''
  u=q('select id,name,email,role,team,roll from users join sessions on id=uid where token=? and expires>? and coalesce(active,1)=1',(tok_hash,now)).fetchone() if tok_hash else None
  if op=='state' and not u:
   # Never leak internal override mode/admin state to unauthenticated callers
   return self.send(dict(demo=demo,now=now,slots=dyn_slots,slot_meta=slot_meta,r=r))
  require(u,'Sign in again')
  state=dict(demo=demo,now=now,slots=dyn_slots,slot_meta=slot_meta,r=r,session_mode=session_mode,manual_round=manual_round)
  uid=u['id'];student=u['role']=='student';admin=u['role']=='admin'
  if op=='logout':
   q('delete from sessions where token=?',(tok_hash,))
   log_auth(c,u['email'],u['role'],'logout',ip,1)
   c.commit();return self.send({},cookie='expired')
  if op=='password':
   require(not student,'Only staff accounts can change passwords here')
   cur_pw=j.get('current');new_pw=j.get('new')
   require(isinstance(cur_pw,str) and isinstance(new_pw,str),'Enter current and new password')
   require(8<=len(new_pw)<=128,'New password must be 8 to 128 characters')
   require(new_pw!=cur_pw,'Choose a different password from your current one')
   stored=q('select pw from users where id=?',(uid,)).fetchone()[0]
   if not hmac.compare_digest(password(cur_pw,stored.split(':')[0]),stored):
    log_auth(c,u['email'],u['role'],'password_change',ip,0);c.commit()
    raise ValueError('Current password is incorrect')
   q('update users set pw=? where id=?',(password(new_pw),uid))
   q('delete from sessions where uid=? and token!=?',(uid,tok_hash))
   log_auth(c,u['email'],u['role'],'password_change',ip,1)
   c.commit();return self.send(dict(message='Password updated'))
  if op=='state':
   state.update(user=dict(u),released=available(now,cfg),contacts=[dict(x) for x in q('select id,label,phone from contacts order by id')])
   lb_vis=bool(cfg['leaderboard_visible'] if 'leaderboard_visible' in cfg.keys() and cfg['leaderboard_visible'] is not None else 1)
   state['leaderboard_visible']=lb_vis
   alias_key=cfg['alias_key'] if 'alias_key' in cfg.keys() and cfg['alias_key'] else ''
   if student:
    hist_rows=q('select r,stamp from attendance where uid=? order by r',(uid,)).fetchall()
    state['history']=[x['r'] for x in hist_rows]
    state['history_detail']=[dict(r=x['r'],stamp=x['stamp']) for x in hist_rows]
    state['team']=[dict(x) for x in q("select id,name,a.stamp from users left join attendance a on a.uid=id and a.r=? where team=? and role='student'",(r,u['team']))]
    # Mask other teams' exact names using irreversible HMAC alias (prevents exposing default team-name passwords)
    state['leaderboard']=build_leaderboard(c,include_admin_info=False,viewer_team=u['team'],alias_key=alias_key) if lb_vis else []
    state['my_help']=[dict(x) for x in q("select id,topic,message,status,reply,stamp,replied_stamp from help_messages where uid=? order by id desc limit 50",(uid,))]
    state['my_feedback_count']=q("select count(*) from feedback where uid=?",(uid,)).fetchone()[0]
    if r:
     prow=q('select code from passes where uid=? and r=?',(uid,r)).fetchone()
     if not prow:
      ensure_pass(c,uid,r);c.commit()
      prow=q('select code from passes where uid=? and r=?',(uid,r)).fetchone()
     state['code']=prow[0]
   else:
    req_r=j.get('view_r')
    num_rounds=len(dyn_slots)
    view_r=req_r if type(req_r)==int and 1<=req_r<=num_rounds else (r if r else 1)
    state['view_r']=view_r
    raw_rows=q("select u.id,u.name,u.team,u.email,coalesce(u.roll,'') as roll,a.stamp,s.name as marked_by,s.email as marked_by_email from users u left join attendance a on a.uid=u.id and a.r=? left join users s on s.id=a.staff where u.role='student' order by u.team,u.name",(view_r,)).fetchall()
    if admin:
     state['rows']=[dict(x,roll=x['roll'] or x['email']) for x in raw_rows]
    else:
     # Data minimization: mask student PII in bulk volunteer overview (unmasked only on physical QR/code /lookup scan)
     state['rows']=[dict(
      id=x['id'],
      name=mask_name(x['name']),
      team=team_alias(x['team'],alias_key) if alias_key else mask_name(x['team']),
      email=mask_email(x['email']),
      roll=mask_roll(x['roll']) if x['roll'] else '—',
      stamp=x['stamp'],
      marked_by=x['marked_by'],
      marked_by_email=x['marked_by_email'],
      masked=True,
     ) for x in raw_rows]
    state['teams_count']=q("select count(distinct team) from users where role='student'").fetchone()[0]
    state['counts']=[q('select count(*) from attendance where r=?',(n,)).fetchone()[0] for n in range(1,num_rounds+1)]
    my_by_round=[q('select count(*) from attendance where staff=? and r=?',(uid,n)).fetchone()[0] for n in range(1,num_rounds+1)]
    state['my_scans']=dict(
     round=my_by_round[r-1] if 1<=r<=num_rounds else 0,
     total=sum(my_by_round)
    )
    state['my_scans_by_round']=my_by_round
    if admin:
     state['staff_list']=[dict(x) for x in q("select u.id,u.role,u.email,u.name,coalesce(u.active,1) as active,(select count(*) from attendance a where a.staff=u.id) as scans,(select max(l.stamp) from auth_log l where l.email=u.email and l.action='login' and l.ok=1) as last_login from users u where u.role in ('volunteer','admin') order by case when u.role='admin' then 0 else 1 end,lower(u.name),lower(u.email)")]
     state['corrections']=[dict(x) for x in q("select c.r,c.was,c.present,c.stamp,c.reason,u.name as student_name,coalesce(u.roll,u.email) as student_roll,u.team,coalesce(a.email,c.admin) as admin_email from corrections c left join users u on u.id=c.uid left join users a on a.id=c.admin order by c.stamp desc limit 100")]
     state['leaderboard']=build_leaderboard(c,include_admin_info=True)
     state['feedback_list']=[dict(x) for x in q("select id,name,team,rating,category,message,stamp from feedback order by id desc limit 200")]
     fb_stats=q("select count(*),avg(rating) from feedback").fetchone()
     state['feedback_count']=fb_stats[0] or 0
     state['feedback_avg']=round(fb_stats[1],1) if fb_stats[1] is not None else None
     state['help_list']=[dict(x) for x in q("select id,name,team,topic,message,status,reply,replied_by,replied_stamp,stamp from help_messages order by case when status='open' then 0 else 1 end,id desc limit 200")]
     state['help_open_count']=q("select count(*) from help_messages where status='open'").fetchone()[0]
   return self.send(state)
  if op=='feedback':
   require(student,'Only students can submit feedback')
   rating=j.get('rating');category=j.get('category','Overall');raw_msg=j.get('message')
   require(type(rating)==int and 1<=rating<=5,'Choose a rating from 1 to 5 stars')
   require(isinstance(category,str) and category in FEEDBACK_CATS,'Choose a valid feedback category')
   require(isinstance(raw_msg,str),'Enter your feedback message')
   msg=raw_msg.strip()
   require(3<=len(msg)<=800,'Feedback message must be 3 to 800 characters')
   recent=q("select count(*) from feedback where uid=? and stamp>?",(uid,now-60)).fetchone()[0]
   require(recent<3,'Wait a moment before submitting another feedback note')
   q("insert into feedback(uid,name,team,rating,category,message,stamp) values(?,?,?,?,?,?,?)",(uid,u['name'],u['team'],rating,category,msg,now))
   fid=q('select last_insert_rowid()').fetchone()[0]
   c.commit();return self.send(dict(ok=True,id=fid))
  if op=='help':
   require(student,'Only students can send help requests')
   topic=j.get('topic','Technical');raw_msg=j.get('message')
   require(isinstance(topic,str) and topic in HELP_TOPICS,'Choose a valid help topic')
   require(isinstance(raw_msg,str),'Enter your help message')
   msg=raw_msg.strip()
   require(3<=len(msg)<=800,'Help message must be 3 to 800 characters')
   recent=q("select count(*) from help_messages where uid=? and stamp>?",(uid,now-60)).fetchone()[0]
   require(recent<5,'Wait a moment before sending another help message')
   q("insert into help_messages(uid,name,team,topic,message,status,reply,stamp) values(?,?,?,?,?,'open','',?)",(uid,u['name'],u['team'],topic,msg,now))
   hid=q('select last_insert_rowid()').fetchone()[0]
   c.commit();return self.send(dict(ok=True,id=hid))
  if op=='qr':
   require(student and r and r==j.get('r'))
   prow=q('select code from passes where uid=? and r=?',(uid,r)).fetchone()
   if not prow:
    ensure_pass(c,uid,r);c.commit()
    prow=q('select code from passes where uid=? and r=?',(uid,r)).fetchone()
   out=io.BytesIO();qrcode.make(prow[0]).save(out,format='PNG');return self.send(out.getvalue(),'image/png')
  if op=='pdf':
   require(student and available(now,cfg));return self.send(certificate(u),'application/pdf',filename='ABHINAVA.pdf')
  if op in ('lookup','mark'):
   code=j.get('code');req_round=j.get('r')
   require(not student and r and type(req_round)==int and req_round==r,'Window closed or round changed')
   require(isinstance(code,str) and len(code.strip())==6,'Enter a six-character code')
   x=q('select id,name,team,coalesce(roll,email) as roll from users join passes on id=uid where code=? and r=?',(code.strip().upper(),r)).fetchone()
   require(x,'Invalid or expired code')
   existing=q('select a.stamp,s.name as marked_by,s.email as marked_by_email from attendance a left join users s on s.id=a.staff where a.uid=? and a.r=?',(x['id'],r)).fetchone()
   if op=='mark':
    require(type(j.get('id'))==int and x['id']==j['id'],'Student mismatch. Look up the code again.')
    saved=q('insert or ignore into attendance values(?,?,?,?)',(x['id'],r,now,uid)).rowcount;c.commit()
    if saved:return self.send(dict(message='Attendance recorded',already=False,stamp=now,marked_by=u['name']))
    if not existing:
     existing=q('select a.stamp,s.name as marked_by,s.email as marked_by_email from attendance a left join users s on s.id=a.staff where a.uid=? and a.r=?',(x['id'],r)).fetchone()
    return self.send(dict(message='Already present',already=True,stamp=existing['stamp'] if existing else None,marked_by=(existing['marked_by'] or existing['marked_by_email']) if existing else None))
   return self.send(dict(x,done=bool(existing),marked_at=existing['stamp'] if existing else None,marked_by=(existing['marked_by'] or existing['marked_by_email']) if existing else None))
  require(admin)
  if op=='practice' and demo and j.get('r') in range(len(dyn_slots)+1):q('update config set practice=?',(j['r'],))
  elif op=='session':
   mode=j.get('mode')
   require(mode in ('auto','open','closed'),'Invalid session mode')
   if mode=='open':
    rn=j.get('round')
    require(type(rn)==int and 1<=rn<=len(dyn_slots),f'Choose a round between 1 and {len(dyn_slots)}')
    if demo:q('update config set practice=?,manual_mode=?,manual_round=?',(rn,'open',rn))
    else:q('update config set manual_mode=?,manual_round=?',('open',rn))
    log_auth(c,u['email'],'admin',f'session_open_r{rn}',ip,1)
   elif mode=='closed':
    if demo:q('update config set practice=0,manual_mode=?,manual_round=0',('closed',))
    else:q('update config set manual_mode=?,manual_round=0',('closed',))
    log_auth(c,u['email'],'admin','session_close',ip,1)
   else:
    if demo:q('update config set practice=?,manual_mode=?,manual_round=0',(current(now,dyn_slots),'auto'))
    else:q('update config set manual_mode=?,manual_round=0',('auto',))
    log_auth(c,u['email'],'admin','session_auto',ip,1)
   c.commit()
   new_cfg=q('select * from config').fetchone()
   nr,nm=effective_round(now,new_cfg,dyn_slots)
   return self.send(dict(r=nr,session_mode=nm,manual_round=new_cfg['manual_round']))
  elif op=='session/create':
   raw_label=j.get('label','');date_str=j.get('date');start_str=j.get('start');end_str=j.get('end');open_now=bool(j.get('open_now',False))
   require(isinstance(raw_label,str),'Invalid session label')
   label=' '.join(raw_label.replace('\r',' ').replace('\n',' ').split())
   require(len(label)<=60,'Session label must be 60 characters or fewer')
   start_ts=parse_ist_dt(date_str,start_str)
   end_ts=parse_ist_dt(date_str,end_str)
   require(end_ts>start_ts,'End time must be after start time')
   require(300<=end_ts-start_ts<=86400,'Session duration must be between 5 minutes and 24 hours')
   q('begin immediate')
   max_r=q('select coalesce(max(r),0) from attendance_rounds').fetchone()[0]
   require(max_r<MAX_ROUNDS,f'Maximum of {MAX_ROUNDS} attendance sessions reached')
   next_r=max_r+1
   q('insert into attendance_rounds(r,label,start_ts,end_ts,created_by,created_stamp) values(?,?,?,?,?,?)',(next_r,label,start_ts,end_ts,u['email'],now))
   student_ids=[x[0] for x in q("select id from users where role='student'").fetchall()]
   codes_created=0
   for sid in student_ids:
    if ensure_pass(c,sid,next_r):codes_created+=1
   if open_now:
    if demo:q('update config set practice=?,manual_mode=?,manual_round=?',(next_r,'open',next_r))
    else:q('update config set manual_mode=?,manual_round=?',('open',next_r))
   log_auth(c,u['email'],'admin',f'session_create_r{next_r}',ip,1)
   c.commit()
   new_slots,new_meta=get_rounds(c)
   new_cfg=q('select * from config').fetchone()
   nr,nm=effective_round(now,new_cfg,new_slots)
   return self.send(dict(r=next_r,label=label,start=start_ts,end=end_ts,codes_created=codes_created,active_r=nr,session_mode=nm,manual_round=new_cfg['manual_round'],slots=new_slots,slot_meta=new_meta))
  elif op=='session/delete':
   rn=j.get('round')
   require(type(rn)==int and rn>len(DEFAULT_SLOTS),'Only custom sessions can be removed')
   q('begin immediate')
   max_r=q('select coalesce(max(r),0) from attendance_rounds').fetchone()[0]
   require(rn==max_r,'Only the latest custom session can be removed')
   att_cnt=q('select count(*) from attendance where r=?',(rn,)).fetchone()[0]
   corr_cnt=q('select count(*) from corrections where r=?',(rn,)).fetchone()[0]
   require(att_cnt==0 and corr_cnt==0,'Cannot remove a session that already has attendance or correction records')
   q('delete from passes where r=?',(rn,))
   q('delete from attendance_rounds where r=?',(rn,))
   cur_cfg=q('select * from config').fetchone()
   if cur_cfg['manual_round']==rn:
    q('update config set manual_mode=?,manual_round=0',('auto',))
   if demo and cur_cfg['practice']==rn:
    q('update config set practice=0')
   log_auth(c,u['email'],'admin',f'session_delete_r{rn}',ip,1)
   c.commit()
   new_slots,new_meta=get_rounds(c)
   new_cfg=q('select * from config').fetchone()
   nr,nm=effective_round(now,new_cfg,new_slots)
   return self.send(dict(deleted=rn,active_r=nr,session_mode=nm,manual_round=new_cfg['manual_round'],slots=new_slots,slot_meta=new_meta))
  elif op=='contact':
   raw_label=j.get('label');raw_phone=j.get('phone')
   require(isinstance(raw_label,str) and isinstance(raw_phone,str),'Enter a contact name and phone number')
   label=raw_label.strip();phone=re.sub(r'[ ()-]','',raw_phone)
   require(0<len(label)<=60 and re.fullmatch(r'\+?[0-9]{7,15}',phone),'Enter a contact name and valid phone number')
   slot=j.get('slot',1)
   require(slot in (1,2),'Invalid contact slot')
   q('insert or replace into contacts values(?,?,?)',(slot,label,phone))
  elif op=='correct':
   n=j.get('round');who=j.get('student');raw_reason=j.get('reason');present=j.get('present')
   require(type(n)==int and 1<=n<=len(dyn_slots) and (demo or now>=dyn_slots[n-1][0] or n==r),'Round has not started yet (open it first if needed)')
   require(type(who)==int and isinstance(raw_reason,str) and type(present)==bool,'Check student, status and reason')
   reason=raw_reason.strip()
   require(3<=len(reason)<=300 and q("select 1 from users where id=? and role='student'",(who,)).fetchone(),'Check student and reason')
   q('begin immediate')
   old=q('select stamp,staff from attendance where uid=? and r=?',(who,n)).fetchone()
   require(bool(old)!=present,'Student already has that status')
   if present:q('insert into attendance values(?,?,?,?)',(who,n,now,uid))
   else:q('delete from attendance where uid=? and r=?',(who,n))
   q('insert into corrections values(?,?,?,?,?,?,?,?)',(who,n,old[0] if old else None,old[1] if old else None,present,uid,now,reason))
  elif op=='release' and demo:
   require(type(j.get('on'))==bool,'Choose whether certificates are released')
   q('update config set released=?',(int(j['on']),))
  elif op=='score':
   raw_team=j.get('team');eval_r=j.get('round');raw_score=j.get('score');raw_note=j.get('note','')
   require(isinstance(raw_team,str) and raw_team.strip(),'Choose a team')
   team=raw_team.strip()
   require(type(eval_r)==int and 1<=eval_r<=4,'Choose an evaluation round from 1 to 4')
   require(isinstance(raw_note,str) and len(raw_note.strip())<=240,'Note must be 240 characters or fewer')
   require(q("select 1 from users where role='student' and team=?",(team,)).fetchone(),'Team not found')
   if raw_score is None or raw_score=='':
    q('delete from scores where team=? and eval_r=?',(team,eval_r))
    log_auth(c,u['email'],'admin',f'score_clear_r{eval_r}',ip,1)
   else:
    require(isinstance(raw_score,(int,float)) and not isinstance(raw_score,bool) and math.isfinite(raw_score),'Enter a valid numeric score')
    val=round(float(raw_score),2)
    require(0<=val<=1000,'Score must be between 0 and 1000')
    q('insert or replace into scores(team,eval_r,score,note,admin,stamp) values(?,?,?,?,?,?)',(team,eval_r,val,raw_note.strip(),u['email'],now))
    log_auth(c,u['email'],'admin',f'score_set_r{eval_r}',ip,1)
   c.commit();return self.send(dict(ok=True,leaderboard=build_leaderboard(c,include_admin_info=True)))
  elif op=='leaderboard/toggle':
   vis=j.get('visible')
   require(type(vis)==bool,'Choose whether leaderboard is visible')
   q('update config set leaderboard_visible=?',(int(vis),))
   log_auth(c,u['email'],'admin','leaderboard_show' if vis else 'leaderboard_hide',ip,1)
   c.commit();return self.send(dict(ok=True,leaderboard_visible=vis))
  elif op=='help/reply':
   hid=j.get('id');status=j.get('status','resolved');raw_reply=j.get('reply','')
   require(type(hid)==int and status in ('open','resolved') and isinstance(raw_reply,str),'Check help reply fields')
   reply=raw_reply.strip()
   require(len(reply)<=600,'Reply must be 600 characters or fewer')
   updated=q("update help_messages set status=?,reply=?,replied_by=?,replied_stamp=? where id=?",(status,reply,u['email'],now,hid)).rowcount
   require(updated,'Help message not found')
   log_auth(c,u['email'],'admin',f'help_{status}',ip,1)
   c.commit();return self.send(dict(ok=True))
  elif op=='import':
   result=roster(c,raw);c.commit();return self.send(result)
  elif op=='student/add':
   raw_name=j.get('name');raw_email=j.get('email');raw_team=j.get('team');raw_roll=j.get('roll','');raw_pw=j.get('pw','')
   require(isinstance(raw_name,str) and isinstance(raw_email,str) and isinstance(raw_team,str) and isinstance(raw_roll,str) and isinstance(raw_pw,str),'Check student fields')
   name=raw_name.strip();email=raw_email.strip().lower();team=raw_team.strip();roll=raw_roll.strip().upper() or None
   require(name and team and max(len(name),len(team))<=90,'Enter a valid student name and team name (max 90 chars)')
   require(len(email)<=254 and EMAIL_RE.fullmatch(email),'Enter a valid Unstop email')
   require(not roll or len(roll)<=40,'Roll number must be 40 characters or fewer')
   require(not q('select 1 from users where email=?',(email,)).fetchone(),'A student/account with that email already exists')
   if roll:require(not q('select 1 from users where roll=?',(roll,)).fetchone(),'That roll number already exists')
   use_pw=raw_pw if raw_pw!='' else team
   require(1<=len(use_pw)<=128,'Password must be 1 to 128 characters')
   sid=add(c,'student',email,name,team,use_pw)
   c.execute('update users set roll=? where id=?',(roll,sid))
   log_auth(c,email,'student','student_create',ip,1)
   c.commit();return self.send(dict(id=sid,email=email,name=name,team=team,roll=roll,pw=use_pw,custom_pw=(raw_pw!='')))
  elif op=='student/password':
   sid=j.get('id');mode=j.get('mode','auto');raw_pw=j.get('pw','')
   require(type(sid)==int and mode in ('auto','custom','team'),'Invalid password reset request')
   target=q("select id,email,name,team from users where id=? and role='student'",(sid,)).fetchone()
   require(target,'Student account not found')
   if mode=='team':new_pw=target['team']
   elif mode=='custom':
    require(isinstance(raw_pw,str) and 4<=len(raw_pw)<=128,'Custom password must be 4 to 128 characters')
    new_pw=raw_pw
   else:new_pw=secrets.token_urlsafe(10)
   q('update users set pw=? where id=?',(password(new_pw),sid))
   q('delete from sessions where uid=?',(sid,))
   log_auth(c,target['email'],'student','student_reset_pw',ip,1)
   c.commit();return self.send(dict(id=sid,email=target['email'],name=target['name'],team=target['team'],pw=new_pw,mode=mode))
  elif op=='staff':
   raw_email=j.get('email');raw_name=j.get('name','');raw_role=j.get('role','volunteer');raw_pw=j.get('pw','')
   require(isinstance(raw_email,str) and isinstance(raw_name,str) and isinstance(raw_pw,str) and raw_role in ('volunteer','admin'),'Enter a valid staff email and role')
   email=raw_email.strip().lower();name=raw_name.strip()
   require(EMAIL_RE.fullmatch(email),'Enter a valid staff email')
   require(len(name)<=90,'Name must be 90 characters or fewer')
   require(not q('select 1 from users where email=?',(email,)).fetchone(),'An account with that email already exists')
   if raw_pw!='':
    require(8<=len(raw_pw)<=128,'Custom staff password must be 8 to 128 characters')
    pw=raw_pw
   else:pw=secrets.token_urlsafe(12)
   display=name or email
   vid=add(c,raw_role,email,display,'',pw)
   log_auth(c,email,raw_role,'staff_create',ip,1)
   c.commit();return self.send(dict(id=vid,email=email,name=display,role=raw_role,pw=pw))
  elif op=='staff/update':
   tid=j.get('id');action=j.get('action')
   require(type(tid)==int and action in ('reset','toggle','rename'),'Invalid staff action')
   target=q("select id,email,name,coalesce(active,1) as active from users where id=? and role='volunteer'",(tid,)).fetchone()
   require(target,'Volunteer account not found')
   if action=='reset':
    raw_pw=j.get('pw','')
    if raw_pw!='':
     require(isinstance(raw_pw,str) and 8<=len(raw_pw)<=128,'Custom password must be 8 to 128 characters')
     pw=raw_pw
    else:pw=secrets.token_urlsafe(12)
    q('update users set pw=? where id=?',(password(pw),tid))
    q('delete from sessions where uid=?',(tid,))
    log_auth(c,target['email'],'volunteer','staff_reset_pw',ip,1)
    c.commit();return self.send(dict(id=tid,email=target['email'],name=target['name'],pw=pw))
   elif action=='toggle':
    new_active=0 if target['active'] else 1
    q('update users set active=? where id=?',(new_active,tid))
    if not new_active:q('delete from sessions where uid=?',(tid,))
    log_auth(c,target['email'],'volunteer','staff_enable' if new_active else 'staff_disable',ip,1)
    c.commit();return self.send(dict(id=tid,active=new_active))
   else:
    raw_name=j.get('name','')
    require(isinstance(raw_name,str) and len(raw_name.strip())<=90,'Volunteer name must be 90 characters or fewer')
    new_name=raw_name.strip() or target['email']
    q('update users set name=? where id=?',(new_name,tid))
    log_auth(c,target['email'],'volunteer','staff_rename',ip,1)
    c.commit();return self.send(dict(id=tid,name=new_name))
  elif op=='export':
   round_headers=[f"Round {m['r']}"+(f" ({m['label']})" if m['label'] else '') for m in slot_meta]
   book=openpyxl.Workbook();s=book.active;s.title='Attendance IST';s.append(['Name','Roll Number','Team','Unstop Email']+round_headers)
   for person in q("select * from users where role='student' order by team,name"):
    times={x['r']:datetime.fromtimestamp(x['stamp'],IST).strftime('%d %b %H:%M:%S') for x in q('select * from attendance where uid=?',(person['id'],))}
    s.append([person[k] for k in ('name','roll','team','email')]+[times.get(m['r'],'') for m in slot_meta])
    for cell in s[s.max_row][:4]:cell.data_type='s'
   s.freeze_panes='E2'
   for col_idx in range(1,5+len(slot_meta)):s.column_dimensions[get_column_letter(col_idx)].width=30
   log=book.create_sheet('Corrections')
   log.append(['Roll or email','Round','New status','Admin','Corrected IST','Previous mark IST','Reason'])
   for x in q('select c.*,coalesce(u.roll,u.email) as roll,coalesce(a.email,c.admin) as admin_email from corrections c left join users u on u.id=c.uid left join users a on a.id=c.admin'):
    stamp=lambda t:datetime.fromtimestamp(t,IST).strftime('%Y-%m-%d %H:%M:%S') if t else ''
    log.append([x['roll'],x['r'],'Present' if x['present'] else 'Absent',x['admin_email'],stamp(x['stamp']),stamp(x['was']),x['reason']])
    for cell in log[log.max_row]:
     if isinstance(cell.value,str):cell.data_type='s'
   for key in 'ABCDEFG':log.column_dimensions[key].width=28
   sc=book.create_sheet('Evaluation Scores')
   sc.append(['Rank','Team','Round 1','Round 2','Round 3','Round 4','Total'])
   for item in build_leaderboard(c,include_admin_info=False):
    sc.append([item['rank'],item['team'],item['r1'],item['r2'],item['r3'],item['r4'],item['total']])
    sc[sc.max_row][1].data_type='s'
   for key in 'ABCDEFG':sc.column_dimensions[key].width=20
   fb=book.create_sheet('Feedback')
   fb.append(['Time IST','Name','Team','Rating','Category','Message'])
   for x in q('select stamp,name,team,rating,category,message from feedback order by id desc'):
    ts=datetime.fromtimestamp(x['stamp'],IST).strftime('%Y-%m-%d %H:%M:%S')
    fb.append([ts,x['name'],x['team'],x['rating'],x['category'],x['message']])
    for cell in fb[fb.max_row]:
     if isinstance(cell.value,str):cell.data_type='s'
   for key in 'ABCDEF':fb.column_dimensions[key].width=26
   hm=book.create_sheet('Help Messages')
   hm.append(['Time IST','Name','Team','Topic','Status','Message','Reply','Replied By'])
   for x in q('select stamp,name,team,topic,status,message,reply,replied_by from help_messages order by id desc'):
    ts=datetime.fromtimestamp(x['stamp'],IST).strftime('%Y-%m-%d %H:%M:%S')
    hm.append([ts,x['name'],x['team'],x['topic'],x['status'],x['message'],x['reply'] or '',x['replied_by'] or ''])
    for cell in hm[hm.max_row]:
     if isinstance(cell.value,str):cell.data_type='s'
   for key in 'ABCDEFGH':hm.column_dimensions[key].width=26
   out=io.BytesIO();book.save(out);return self.send(out.getvalue(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',filename='Attendance.xlsx')
  else:raise ValueError('Unavailable')
  c.commit();self.send({})
FEEDBACK_CATS=('Overall','Problem Statements','Venue & Facilities','Mentors & Judging','Technical / Portal','Other')
HELP_TOPICS=('Technical','Problem Statement','Venue / Logistics','Team / Account','Rules / Judging','Other')
def build_leaderboard(c,include_admin_info=False,viewer_team=None,alias_key=''):
 teams=c.execute("select team,count(*) as members from users where role='student' group by team order by lower(team)").fetchall()
 score_rows=c.execute("select team,eval_r,score,note from scores").fetchall()
 by_team={}
 for sr in score_rows:
  d=by_team.setdefault(sr['team'],{})
  d[sr['eval_r']]=(sr['score'],sr['note'] or '')
 items=[]
 for t in teams:
  sd=by_team.get(t['team'],{})
  rvals=[sd[k][0] if k in sd else None for k in range(1,5)]
  total=round(sum(v for v in rvals if v is not None),2)
  is_mine=bool(viewer_team is not None and t['team']==viewer_team)
  shown_team=t['team'] if (include_admin_info or is_mine or not alias_key) else team_alias(t['team'],alias_key)
  entry=dict(team=shown_team,r1=rvals[0],r2=rvals[1],r3=rvals[2],r4=rvals[3],total=total)
  if viewer_team is not None:entry['is_mine']=is_mine
  if include_admin_info:
   entry['members']=t['members']
   entry['notes']={f'r{k}':sd[k][1] for k in range(1,5) if k in sd and sd[k][1]}
  items.append(entry)
 items.sort(key=lambda x:(-x['total'],x['team'].lower()))
 prev_total=None;rank=0
 for idx,it in enumerate(items,1):
  if prev_total is None or it['total']!=prev_total:
   rank=idx;prev_total=it['total']
  it['rank']=rank
 return items
class Server(ThreadingHTTPServer):request_queue_size=512
if __name__=='__main__':
 init();server=Server((host,port),Handler);url=f'http://{host}:{port}/';print(url,flush=True)
 if '--quiet' not in sys.argv:webbrowser.open(url)
 server.serve_forever()



