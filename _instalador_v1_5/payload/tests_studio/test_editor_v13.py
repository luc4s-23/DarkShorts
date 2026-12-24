"""Regression coverage for the source preview and editorial timing."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

from darkshorts_studio import dashboard as d
from darkshorts_studio.composer import hook_duration, plan_hook_duration


class EditorV13Test(unittest.TestCase):
    def test_event_times_relative_to_source(self):
        clip={'start_seconds':720,'events':[
            {'event_type':'knock','timestamp_seconds':723.45},
            {'event_type':'elimination','timestamp_seconds':729},
            {'event_type':'knock','timestamp_seconds':719},
            {'event_type':'knock','timestamp_seconds':730},
            {'event_type':'knock','timestamp_seconds':'nan'},
            {'event_type':'unknown','timestamp_seconds':721},
            {}
        ]}
        self.assertEqual(d.revision_events(clip,10),[
            {'type':'knock','label':'Atordoamento','seconds':3.45},
            {'type':'elimination','label':'Eliminação','seconds':9.0}
        ])
        self.assertEqual(d.revision_events({},10),[])

    def test_legacy_hook_duration(self):
        self.assertEqual(plan_hook_duration({}),3)
        self.assertEqual(plan_hook_duration({'branding':{'hook_end':2}}),3)
        self.assertEqual(plan_hook_duration({'branding':{'hook_duration_seconds':0}}),0)
        self.assertEqual(hook_duration('5.25'),5.25)

    def test_invalid_hook_duration(self):
        for value in ('nan','inf',-1,16,'',None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError,'gancho'): hook_duration(value)

    def test_style_restore_and_missing_assets(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d,'WORK',Path(tmp)):
            assets=Path(tmp)/'visual_assets';assets.mkdir()
            font='a'*32+'.ttf';(assets/font).write_bytes(b'sample')
            style=d.revision_style({'visual_style':{'font':font,'top':'b'*32+'.png','bottom':'../outside.png','font_size':59,'accent':'#123456','background':'invalid'}})
            self.assertEqual(style,{'font':font,'font_size':59,'accent':'#123456','text_color':'#ffffff','background':'#101827'})
            self.assertEqual(d.revision_style({})['font_size'],48)

    def test_source_route_ranges_and_id_safety(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d,'WORK',Path(tmp)):
            clip_path=Path(tmp)/'analysis'/'clip.mp4';clip_path.parent.mkdir()
            payload=bytes(range(200));clip_path.write_bytes(payload)
            outside=Path(tmp)/'outside.mp4';outside.write_bytes(b'private')
            plan={'title':'Teste','hook':'Gancho','branding':{'hook_duration_seconds':1.5}}
            row={'id':'real','clip_id':'clip_001'}
            clip={'start_seconds':50,'events':[{'event_type':'knock','timestamp_seconds':51}]}
            final={'videos':[{'clip_id':'clip_001','layout':'hibrido'}],'mode':'editorial'}
            def context(key):
                if key=='real':return row,plan,clip,clip_path,final
                if key=='escape':return row,plan,clip,outside,final
                raise ValueError('não encontrado')
            with patch.object(d,'edit_context',side_effect=context),patch.object(d,'revision_duration',return_value=10):
                server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                base='http://127.0.0.1:'+str(server.server_port)
                try:
                    def get(path,range=None):
                        return urllib.request.urlopen(urllib.request.Request(base+path,headers={'Range':range} if range else {}))
                    with get('/edit-info?id=real') as r:
                        data=json.load(r)
                        self.assertEqual(data['duration'],10)
                        self.assertEqual(data['events'][0]['seconds'],1)
                        self.assertEqual(data['hook_duration_seconds'],1.5)
                    with get('/edit-source?id=real') as r:self.assertEqual(r.read(),payload)
                    with get('/edit-source?id=real','bytes=10-19') as r:
                        self.assertEqual(r.status,206);self.assertEqual(r.headers['Content-Range'],'bytes 10-19/200');self.assertEqual(r.read(),payload[10:20])
                    with get('/edit-source?id=real','bytes=-5') as r:self.assertEqual(r.read(),payload[-5:])
                    for query,range_header,code in [('real','bytes=201-',416),('bad',None,404),('escape',None,404)]:
                        with self.assertRaises(urllib.error.HTTPError) as err:get('/edit-source?id='+query,range_header)
                        self.assertEqual(err.exception.code,code);err.exception.close()
                    self.assertEqual(clip_path.read_bytes(),payload)
                finally:
                    server.shutdown();server.server_close();thread.join(timeout=5)

if __name__=='__main__':unittest.main()
