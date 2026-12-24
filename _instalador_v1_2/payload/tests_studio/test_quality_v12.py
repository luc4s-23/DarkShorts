"""V1.2 selector and gap detector: isolated deterministic fixtures."""
import unittest
from unittest.mock import patch
from darkshorts_studio import detector as d, quality as q, clip_selector as s, creative

def hit(t,text,confidence=.90,region='experience_notification'):
    return dict(timestamp_seconds=t,text=text,confidence=confidence,region=region)

def candidate(a,b,hits=(),category='possible_combat',conf=.70,**more):
    return dict(start_seconds=a,end_seconds=b,investigated_start_seconds=max(0,a-3),investigated_end_seconds=b+3,
                provisional_category=category,confidence=conf,ocr_results=list(hits),**more)

def select(rows,policy='balanced',include=True,duration=200,limit=10,audit=None):
    data={'duration_seconds':duration,'candidates':rows}
    return s.plan(data,limit,include,policy=policy,audit=audit)

class SelectorTest(unittest.TestCase):
    def test_solo_direct_elimination(self):
        x=select([candidate(10,25,[hit(20,'ELIMINAÇÃO')])])
        self.assertEqual([c['category'] for c in x],['elimination'])
        self.assertLessEqual(x[0]['start_seconds'],12)
        self.assertGreaterEqual(x[0]['end_seconds'],25)
        self.assertTrue(x[0]['requires_human_review'])

    def test_squad_events_across_candidates(self):
        rows=[candidate(144,152,[hit(151,'ATORDOAMENTO'),hit(151.5,'ATORDOAMENTO')]),
              candidate(164,169,[hit(167,'ESCUDO QUEBRADO'),hit(168,'ELIMINAÇÃO')])]
        x=select(rows)
        self.assertEqual(len(x),1)
        self.assertEqual(x[0]['category'],'sequence')
        self.assertEqual([e['event_type'] for e in x[0]['events']],['knock','elimination'])
        self.assertLess(x[0]['start_seconds'],151)
        self.assertGreater(x[0]['end_seconds'],168)

    def test_knock_not_promoted_by_audio(self):
        x=select([candidate(12,25,[hit(22,'ATORDOAMENTO')])])
        self.assertEqual(x[0]['category'],'knock')
        self.assertNotIn('elimination',[e['event_type'] for e in x[0]['events']])

    def test_shield_only_is_combat_and_not_when_disabled(self):
        rows=[candidate(40,50,[hit(46,'ESCUDO QUEBRADO'),hit(46.5,'ESCUDO QUEBRADO')])]
        self.assertEqual(select(rows)[0]['category'],'combat')
        self.assertTrue(select(rows)[0]['combat_evidence'])
        self.assertEqual(select(rows,include=False),[])

    def test_simultaneous_hud_labels(self):
        x=select([candidate(10,20,[hit(17,'ESCUDO QUEBRADO ATORDOAMENTO'),hit(17.5,'ESCUDO QUEBRADO ATORDOAMENTO')])])
        self.assertEqual(x[0]['category'],'knock')
        self.assertEqual(len(x[0]['combat_evidence']),1)

    def test_kill_feed_not_own_elimination(self):
        rows=[candidate(10,20,[hit(17,'Player eliminou outro',region='kill_feed')])]
        self.assertEqual(select(rows),[])

    def test_explicit_assist_not_elimination(self):
        x=select([candidate(10,20,[hit(17,'ASSISTÊNCIA NA ELIMINAÇÃO')])])
        self.assertEqual(x[0]['category'],'combat')
        self.assertEqual(x[0]['events'],[])

    def test_single_moderate_reading_preserved_balanced(self):
        rows=[candidate(145,159,[hit(150.5,'eet EXP ELIMINAÇÃO | so',.616)])]
        self.assertEqual(select(rows)[0]['category'],'elimination')
        self.assertEqual(select(rows,'strict'),[])

    def test_repeated_moderate_readings_strict(self):
        self.assertEqual(select([candidate(10,20,[hit(17,'ELIMINAÇÃO',.51),hit(17.5,'ELIMINAÇÃO',.48)])],'strict')[0]['category'],'elimination')

    def test_low_confidence_not_promoted(self):
        self.assertEqual(select([candidate(10,20,[hit(17,'ELIMINAÇÃO',.25)])]),[])

    def test_duplicate_samples_do_not_fake_corroboration(self):
        rows=[candidate(10,20,[hit(17,'ELIMINAÇÃO',.62)]),candidate(12,21,[hit(17,'ELIMINAÇÃO',.62)])]
        self.assertEqual(select(rows,'strict'),[])
        x=select(rows)
        self.assertEqual(len(x),1)
        self.assertEqual(x[0]['events'][0]['observations'],1)

    def test_persistent_notification_one_event_bounded_cut(self):
        hits=[hit(t/2,'ELIMINAÇÃO') for t in range(40,200)]
        x=select([candidate(10,100,hits)])
        self.assertEqual(len(x),1)
        self.assertEqual(len(x[0]['events']),1)
        self.assertLessEqual(x[0]['duration_seconds'],58)

    def test_distant_events_same_long_window_split(self):
        x=select([candidate(5,150,[hit(25,'ELIMINAÇÃO'),hit(95,'ELIMINAÇÃO')])])
        self.assertEqual(len(x),2)
        self.assertTrue(all(c['duration_seconds']<=58 for c in x))
        self.assertEqual({e['timestamp_seconds'] for c in x for e in c['events']},{25,95})

    def test_no_clip_filler(self):
        rows=[candidate(15,29,[],visual_indicators={'active_sequence_frames':12,'center_sequence_frames':0},audio_indicators={'active_audio_bins':10})]
        a=[]
        self.assertEqual(select(rows,audit=a),[])
        self.assertFalse(a[0]['accepted'])

    def test_sustained_correlated_audiovisual_only_balanced(self):
        points=[dict(type='visual',signal='center_action_score',timestamp_seconds=t) for t in (20,20.5,21)]
        points += [dict(type='audio',timestamp_seconds=t) for t in (20,20.5,21)]
        rows=[candidate(18,24,[],visual_indicators={'center_sequence_frames':3,'max_changed_pixel_ratio':.3},audio_indicators={'active_audio_bins':3},evidences=points)]
        x=select(rows)
        self.assertEqual(x[0]['evidence_level'],'audiovisual_only')
        self.assertEqual(select(rows,'strict'),[])
        self.assertEqual(select(rows,include=False),[])

    def test_long_av_window_anchors_to_actual_activity(self):
        points=[dict(type='visual',signal='center_action_score',timestamp_seconds=t) for t in (70,70.5,71)]
        points += [dict(type='audio',timestamp_seconds=t) for t in (70,70.5,71)]
        rows=[candidate(5,90,[],visual_indicators={'center_sequence_frames':3,'max_changed_pixel_ratio':.3},audio_indicators={'active_audio_bins':3},evidences=points)]
        x=select(rows)
        self.assertGreaterEqual(x[0]['start_seconds'],64)
        self.assertGreater(x[0]['end_seconds'],71)

    def test_scene_jump_rejects_av_only(self):
        rows=[candidate(18,24,[],visual_indicators={'center_sequence_frames':10,'max_changed_pixel_ratio':.8},audio_indicators={'active_audio_bins':10})]
        self.assertEqual(select(rows),[])

    def test_no_overlap_or_out_of_bounds(self):
        rows=[candidate(0,100,[hit(1,'ELIMINAÇÃO'),hit(48,'ELIMINAÇÃO'),hit(98,'ELIMINAÇÃO')])]
        x=sorted(select(rows,duration=100),key=lambda y:y['start_seconds'])
        self.assertEqual(len(x),3)
        for a in x:
            self.assertTrue(0<=a['start_seconds']<a['end_seconds']<=100)
        for a,b in zip(x,x[1:]):self.assertLessEqual(a['end_seconds'],b['start_seconds'])

    def test_old_timeline_manifest(self):
        c=candidate(10,20)
        c.pop('ocr_results'); c['event_timeline']=[dict(event_type='elimination',timestamp_seconds=17,observations=2)]
        self.assertEqual(select([c])[0]['category'],'elimination')

    def test_legacy_permissive_policy(self):
        rows=[dict(candidate(10,20),id='cand_001')]
        self.assertEqual(select(rows,'legacy')[0]['category'],'combat')
        self.assertEqual(select(rows),[])

    def test_creative_combat_metadata(self):
        c=select([candidate(10,20,[hit(17,'ESCUDO QUEBRADO')])])[0];c['file']='test.mp4'
        self.assertIn('OCR de combate',creative.build(c)['review_reason'])

class GapTest(unittest.TestCase):
    def test_uncovered_ranges_includes_first_last(self):
        rows=[dict(investigated_start_seconds=3,investigated_end_seconds=8),dict(investigated_start_seconds=7,investigated_end_seconds=15)]
        self.assertEqual(d.uncovered_ranges(rows,20),[(0,3),(15,20)])
        self.assertEqual(d.uncovered_ranges([],20),[(0,20)])
    def test_gap_found_without_av_trigger(self):
        v=dict(visual_score=0,center_action_score=0,kill_feed_change=0,elim_badge_change=0,changed_pixel_ratio=0,luma_delta=0,mean_abs_diff=0)
        frames=[dict(v,timestamp_seconds=i/2) for i in range(40)]
        stats=dict(visual_threshold=.02,center_action_threshold=.02)
        with patch.object(d,'_run_ocr_on_candidate',return_value=[hit(12,'ELIMINATED'),hit(13,'ELIMINATED')]) as ocr:
            rows=d._scan_uncovered('dummy',[(10,18)],'tesseract','eng',frames,[],20,stats,.5)
        self.assertEqual(ocr.call_args.kwargs['sample_interval'],1.0)
        self.assertEqual(rows[0]['discovery_source'],'gap_ocr')
        self.assertEqual(rows[0]['audio_indicators']['active_audio_bins'],0)
        self.assertEqual(select(rows,duration=20)[0]['category'],'elimination')
    def test_assist_classification(self):
        self.assertFalse(d._classify_ocr_text('ASSISTÊNCIA NA ELIMINAÇÃO',.95)['elimination_evidence'])
        self.assertTrue(d._classify_ocr_text('ATORDOAMENTO ESCUDO QUEBRADO',.95)['knock_evidence'])
if __name__=='__main__':unittest.main()
