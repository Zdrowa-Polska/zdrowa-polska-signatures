"""Publish only aggregate gateway health using the VM's existing identity."""
import datetime,json,urllib.request
PROJECT='zdrowa-polska-email-signatures'
METRIC='custom.googleapis.com/zp_gateway/health'
META='http://metadata.google.internal/computeMetadata/v1/'
def metadata(path):
 req=urllib.request.Request(META+path,headers={'Metadata-Flavor':'Google'})
 with urllib.request.urlopen(req,timeout=8) as r:return r.read().decode()
def publish(healthy):
 token=json.loads(metadata('instance/service-accounts/default/token'))['access_token']
 instance=metadata('instance/id');zone=metadata('instance/zone').rsplit('/',1)[-1]
 now=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
 payload={'timeSeries':[{'metric':{'type':METRIC},'resource':{'type':'gce_instance','labels':{'project_id':PROJECT,'instance_id':instance,'zone':zone}},'metricKind':'GAUGE','valueType':'DOUBLE','points':[{'interval':{'endTime':now},'value':{'doubleValue':1.0 if healthy else 0.0}}]}]}
 req=urllib.request.Request('https://monitoring.googleapis.com/v3/projects/'+PROJECT+'/timeSeries',data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method='POST')
 with urllib.request.urlopen(req,timeout=15) as r:assert r.status==200
 print('CLOUD_HEALTH_PUBLISHED',1 if healthy else 0,flush=True)
if __name__=='__main__':publish(True)
