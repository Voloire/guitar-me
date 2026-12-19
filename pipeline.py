"""guitar-me pipeline: audio -> note -> accordi -> tab -> UN PDF, pubblicato in libreria.

    python pipeline.py <audio> [--title "..."] [--tuning SPEC] [--capo N]
                       [--ug-query "..."|--no-ug] [--source-url URL]
                       [--skip-transcribe] [--work-dir DIR] [--keep-work] [--no-publish]

Flusso (tutto in locale):
  1. Basic Pitch -> note                                        [work dir: notes.mid/notes.json]
  2. librosa beat + chroma dalle note + Viterbi -> accordi      [chords.json/chords.txt]
  3. beam search corda/tasto + griglia 1/16 -> tab ASCII        [tab.txt/tab.json]
  4. (opz.) verifica Ultimate Guitar -> ug.json
  5. chordsheet.py -> chordsheet.pdf: info, box diteggiature, giro per battuta,
                      tab grafica e testo locale, confronto UG
  6. publish.py -> ~/Music/sheets/<titolo>.pdf e Drive voloirex:Music/sheets/<titolo>.pdf
  7. rimuove la work dir (resta solo con --keep-work)

Deliverable: un solo PDF per brano nella libreria ~/Music/sheets (locale + Drive).
Ultime righe dello stdout: `RISULTATO: <pdf locale>` e `DRIVE: <remote o ->`.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import chords as chords_mod      # noqa: E402
import chordsheet as chordsheet_mod  # noqa: E402
import publish as publish_mod    # noqa: E402
import tabs as tabs_mod          # noqa: E402
import transcribe as tr_mod      # noqa: E402
import ug as ug_mod              # noqa: E402
from tuning import open_text, parse_tuning, tuning_label  # noqa: E402


def slugify(name: str) -> str:
    s = "".join(c.lower() if c.isalnum() else "-" for c in name)
    while "--" in s:
        s = s.replace("--", "-")
    return s.strip("-")[:60] or "song"


def run(audio: Path, out_dir: Path, skip_transcribe: bool = False,
        tuning: str | None = None, capo: int = 0, title: str | None = None,
        ug_query: str | None = None, no_ug: bool = False,
        source_url: str | None = None, with_tab: bool = True,
        keep_work: bool = False, do_publish: bool = True, lyrics: Path | None = None) -> dict:
    if lyrics is None and audio.with_suffix(".lrc").is_file():
        lyrics = audio.with_suffix(".lrc")
    if lyrics:
        if not lyrics.is_file() or lyrics.suffix.lower() not in (".lrc", ".txt"):
            raise ValueError(f"Serve un file .lrc o .txt leggibile: {lyrics}")
        print(f"[testo] {lyrics.name}")
    open_strings = parse_tuning(tuning)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    title = title or audio.stem
    # il nome file originale puo' avere caratteri non-ANSI (es. '｜'): basic-pitch stampa il
    # percorso su stdout cp1252 -> copia ASCII nella work dir
    if not audio.name.isascii():
        safe = out_dir / f"source{audio.suffix.lower()}"
        if not safe.exists() or safe.stat().st_size != audio.stat().st_size:
            shutil.copy2(audio, safe)
        work_audio = safe
    else:
        work_audio = audio

    notes_json = out_dir / "notes.json"
    if skip_transcribe and notes_json.exists():
        data = json.loads(notes_json.read_text(encoding="utf-8"))
        notes = data["notes"]
        print(f"[transcribe] salto, uso {len(notes)} note gia' presenti")
    else:
        lo, hi = tr_mod.freq_range(open_strings)
        notes = tr_mod.transcribe(work_audio, out_dir, min_freq=lo, max_freq=hi)
        data = json.loads(notes_json.read_text(encoding="utf-8"))
    if not data.get("audio") or not Path(data["audio"]).exists():
        data["audio"] = str(work_audio)
        notes_json.write_text(json.dumps(data, indent=1), encoding="utf-8")

    res = chords_mod.estimate(notes_json)
    (out_dir / "chords.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (out_dir / "chords.txt").write_text(chords_mod.render_text(res), encoding="utf-8")

    tab, meta = tabs_mod.render_tab(notes, res["beat_times"], res["bars"], res["beats_per_bar"],
                                    open_strings, capo)
    (out_dir / "tab.txt").write_text(tab, encoding="utf-8")
    (out_dir / "tab.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")

    # --- verifica Ultimate Guitar (opzionale) --------------------------------
    ug_tab = None
    if ug_query and not no_ug:
        try:
            ug_tab = ug_mod.analyse(ug_query, out_dir / "chords.json")
        except Exception as exc:
            print(f"[ultimate-guitar] ricerca fallita: {exc}")
            ug_tab = None
        if ug_tab:
            (out_dir / "ug.json").write_text(json.dumps(ug_tab, indent=1), encoding="utf-8")
            (out_dir / "ug.txt").write_text(ug_mod.render_report(ug_tab), encoding="utf-8")
            msg = (f"[ultimate-guitar] {ug_tab['song']} - {ug_tab['artist']} v{ug_tab.get('version')} "
                   f"{ug_tab['rating']:.2f}/5 ({ug_tab['votes']} voti) | accordi UG "
                   f"{len(ug_tab['unique_chords'])} ({ug_tab['ug_key']})")
            comp = ug_tab.get("comparison")
            if comp:
                msg += (f" | UG {comp['shift']:+d} semitoni: {comp['root_overlap']}/{comp['root_total']} "
                        f"fondamentali in comune, {comp['full_overlap']}/{comp['full_total']} qualita'")
            print(msg)
        elif ug_query:
            print(f"[ultimate-guitar] nessuna versione Chords trovata per {ug_query!r}")

    # --- PDF unico ------------------------------------------------------------
    pdf_path = chordsheet_mod.render_pdf(out_dir, title=title, with_tab=with_tab,
                                         tuning=tuning, capo=capo, source_url=source_url,
                                         include_ug=bool(ug_tab), lyrics=lyrics)
    print(f"[chordsheet] {pdf_path}")

    published = {"local": None, "drive": None}
    if do_publish:
        published = publish_mod.publish_pdf(pdf_path, publish_mod.pdf_stem(title))
        print(f"[publish] locale: {published['local']}")
        if published["drive"]:
            print(f"[publish] Drive : {published['drive']}")
        else:
            print("[publish] Drive : non copiato (rclone non disponibile o errore)")

    summary = {
        "title": title, "key": res["key"], "key_corr": res["key_corr"], "tempo": res["tempo"],
        "bars": meta["bars"], "notes": len(notes), "dropped": meta["dropped"],
        "tuning": open_text(open_strings), "tuning_label": tuning_label(open_strings),
        "capo": capo, "elapsed": round(time.time() - t0, 1),
        "chordsheet": str(pdf_path), **published,
    }
    if not keep_work and do_publish:
        shutil.rmtree(out_dir, ignore_errors=True)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="audio -> accordi/tab -> un PDF in libreria (~/Music/sheets)")
    ap.add_argument("audio", nargs="?", help="file audio (mp3, wav, ...)")
    ap.add_argument("--title", default=None, help="titolo del brano (nome file PDF e intestazione)")
    ap.add_argument("--tuning", default=None,
                    help="accordatura: preset (standard, drop d, dadgad, open g, eb standard, ...) "
                         "o 6 note 'D-A-D-G-A-D'")
    ap.add_argument("--capo", type=int, default=0, help="capotasto in tasti (0 = nessuno)")
    ap.add_argument("--ug-query", default=None, help="query Ultimate Guitar (es. 'at last etta james')")
    ap.add_argument("--no-ug", action="store_true", help="salta la verifica Ultimate Guitar")
    ap.add_argument("--source-url", default=None, help="URL del video (riga info nel PDF)")
    ap.add_argument("--skip-transcribe", action="store_true", help="riusa notes.json nella work dir")
    ap.add_argument("--work-dir", default=None, help="work dir (default output/<slug>)")
    ap.add_argument("--keep-work", action="store_true", help="non cancellare la work dir")
    ap.add_argument("--no-publish", action="store_true", help="non copiare in ~/Music/sheets ne' su Drive")
    ap.add_argument("--no-tab", action="store_true", help="ometti le pagine di tablatura")
    ap.add_argument("--lyrics", type=Path, help="testo locale .lrc sincronizzato oppure .txt in appendice")
    a = ap.parse_args()
    if not a.audio:
        ap.error("serve il percorso di un file audio")
    audio = Path(a.audio).expanduser().resolve()
    if not audio.is_file():
        print(f"audio non trovato: {audio}")
        return 2
    title = a.title or audio.stem
    work = Path(a.work_dir).expanduser() if a.work_dir else HERE / "output" / slugify(title)
    s = run(audio, work, a.skip_transcribe, a.tuning, a.capo, title, a.ug_query, a.no_ug,
            a.source_url, not a.no_tab, a.keep_work or bool(a.work_dir), not a.no_publish,
            a.lyrics.expanduser().resolve() if a.lyrics else None)
    print(f"\nguitar-me - {s['title']}")
    print(f"  tonalita {s['key']} (corr {s['key_corr']}) | BPM {s['tempo']} | {s['bars']} battute | "
          f"{s['notes']} note | accordatura {s['tuning']} | capo {s['capo'] or 'nessuno'} | "
          f"{s['elapsed']} s")
    print(f"DRIVE: {s['drive'] or '-'}")
    print(f"RISULTATO: {s['local'] or s['chordsheet']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
