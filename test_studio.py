"""Offline regression tests; no user audio, network or library writes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pymupdf

from chordsheet import choose_shape, render_pdf, study_ranges, transpose_name
from tabs import STD, assign_fingerings, render_tab
from tuning import parse_tuning
from ug import parse_wiki


class StudyTest(unittest.TestCase):
    def test_alignment(self):
        for capo in (0, 2):
            clusters = [{'pitches': [p+capo for p in pitches]} for pitches in
                        ([40], [40, 41], [45, 52], [64], [40, 41])]
            chosen = assign_fingerings(clusters, STD, capo)
            self.assertEqual([i for i, v in enumerate(chosen) if v is None], [1, 4])
            for cluster, voicing in zip(clusters, chosen):
                if voicing:
                    pairs = zip(voicing['strings'], voicing['frets'])
                    self.assertEqual(cluster['pitches'], [STD[s]+capo+f for s, f in pairs])

    def test_grid(self):
        notes = [dict(pitch=p, start=t, end=t+.15, amp=1) for p,t in [(41,.18),(76,.26)]]
        _, tab = render_tab(notes, [0, 1, 2, 3], [])
        self.assertEqual(len(set(e['col'] for e in tab['events'])), 2)

    def test_shapes(self):
        events = [{'notes': [{'string': 6-s, 'fret': f} for s, f in enumerate([3,5,5,4,3,3])]}]
        shape, pos, hits = choose_shape('A', events, STD, 2)
        self.assertEqual((shape, pos['baseFret'], len(hits)), ('G', 3, 6))
        self.assertIsNone(choose_shape('A', events, parse_tuning('dadgad'), 0)[1])
        self.assertEqual(transpose_name('F7/A', 2), 'G7/B')

    def test_repeated_sections(self):
        section = '[Verse]\n[ch]F[/ch]\n[Chorus]\n[ch]C[/ch]\n'
        self.assertEqual([s for s, _ in parse_wiki(section*2)['sections']], ['Verse','Chorus']*2)

    def test_pages(self):
        for n in range(1, 320):
            pages = list(study_ranges(n))
            self.assertTrue(all(0 < b-a <= 12 for a,b in pages))
            self.assertEqual([i for a,b in pages for i in range(a,b)], list(range(n)))

    def test_lyrics_and_links(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            bars = [{'start': i*2, 'chord': 'A'} for i in range(13)]
            (out/'chords.json').write_text(json.dumps(dict(bars=bars, tempo=120, duration=26,
                        key='A major', key_corr=.8, beats_per_bar=4)))
            (out/'tab.json').write_text(json.dumps(dict(tuning=STD, capo=2, bars=13, events=[])))
            lrc = out/'demo.lrc'
            lrc.write_text('[offset:+100]\n[00:00.1][00:24.10]Prima frase\n[00:02.10]Seconda frase\n'
                           '[00:04.10]' + 'parola '*40 + 'fine lunga\n', encoding='utf-8')
            path = render_pdf(out, lyrics=lrc, source_url='https://www.youtube.com/watch?v=test')
            with pymupdf.open(path) as doc:
                self.assertEqual([p.get_text().count('Prima frase') for p in doc], [0,1,1,0])
                self.assertGreater(doc[1].search_for('Seconda frase')[0].x0, 300)
                self.assertIn('fine lunga', doc[-1].get_text())
                self.assertIn('t=2s', str(doc[1].get_links()))
                self.assertEqual(len(doc.get_toc()), len(doc))
            plain = out/'demo.txt'
            plain.write_text('Non sincronizzato', encoding='utf-8')
            with pymupdf.open(render_pdf(out, lyrics=plain)) as doc:
                self.assertNotIn('Non sincronizzato', doc[1].get_text())
                self.assertIn('Non sincronizzato', doc[-1].get_text())


if __name__ == '__main__':
    unittest.main()
