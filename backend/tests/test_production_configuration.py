import base64,importlib.util,tempfile,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('production_preflight',root/'deployment/validate_env.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class ProductionConfigurationTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name);self.folder.chmod(0o700)
  self.values={line.split('=',1)[0]:'synthetic-value' for line in (root/'deployment/production.env.example').read_text().splitlines() if line and not line.startswith('#')}
  self.values.update(POSTGRES_DB='synthetic_database',POSTGRES_USER='synthetic_admin',SECRETS_DIR=str(self.folder),PUBLIC_API_HOST='workforce.anstaacademy.online',INGRESS_SUBNET='172.30.250.0/29',CADDY_INGRESS_IP='172.30.250.2',API_INGRESS_IP='172.30.250.3',EMPLOYEE_ID_PREFIX='TEST_',JOINING_DATA_KEY=base64.urlsafe_b64encode(b'X'*32).decode(),ATTENDANCE_TIMEZONE='Asia/Kolkata',ORGANIZATION_TIMEZONE='Asia/Kolkata',DASHBOARD_TIMEZONE='Asia/Kolkata')
  for name,letter in [('postgres_admin_password','A'),('migrator_password','M'),('runtime_password','R')]:p=self.folder/name;p.write_text(letter*32);p.chmod(0o600)
  self.values['DATABASE_URL']='postgresql://workforce_runtime:'+('R'*32)+'@db:5432/synthetic_database';self.values['MIGRATION_DATABASE_URL']='postgresql://workforce_migrator:'+('M'*32)+'@db:5432/synthetic_database'
 def run_config(self):
  p=self.folder/'.env.production';p.write_text('\n'.join(k+'='+v for k,v in self.values.items()));p.chmod(0o600);return module.validate(p)
 def test_valid_synthetic_configuration(self):self.assertEqual(self.run_config()['status'],'passed')
 def test_placeholders_rejected(self):
  self.values['JOINING_DATA_KEY']='__NOT_CONFIGURED__'
  with self.assertRaises(ValueError):self.run_config()
 def test_ip_conflict_rejected(self):
  self.values['API_INGRESS_IP']=self.values['CADDY_INGRESS_IP']
  with self.assertRaises(ValueError):self.run_config()
 def test_external_database_rejected(self):
  self.values['DATABASE_URL']=self.values['DATABASE_URL'].replace('@db:', '@public.example:')
  with self.assertRaises(ValueError):self.run_config()
 def test_runtime_owner_credentials_rejected(self):
  self.values['DATABASE_URL']=self.values['DATABASE_URL'].replace('workforce_runtime','workforce_migrator')
  with self.assertRaises(ValueError):self.run_config()
