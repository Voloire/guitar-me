# guitar-me

Pipeline locale *audio → accordi → tablatura → un solo PDF*, pensata per costruire una libreria
di spartiti fatta **solo di PDF** in `~/Music/sheets` (locale) e `Music/sheets` su Google Drive.

```
MP3/WAV ──(Basic Pitch)──────────────────────> note                [work dir]
        ──(librosa beat + chroma dalle note + Viterbi)─> accordi per battuta
        ──(beam search corda/tasto + griglia 1/16)─> tablatura ASCII
        ──(Ultimate Guitar, opzionale)──────────> verifica accordi
        ──(reportlab + chords-db)──────────────> UN PDF: info + box diteggiature + giro + tab + UG
        ──(publish.py)─────────────────────────> ~/Music/sheets/<titolo>.pdf + Drive voloirex:Music/sheets
```

La work dir con i file intermedi (`notes.json`, `chords.json`, `tab.txt`, ...) viene cancellata alla
fine: il deliverable è solo il PDF. Con `--keep-work` resta per debug.

## Cosa contiene il PDF

1. **Intestazione**: titolo, tonalità stimata (con correlazione), BPM, metro assunto, battute,
   accordatura, capotasto, nota sul metodo, data, URL sorgente (se passato).
2. **Diteggiature degli accordi**: un box per ogni accordo usato (ordine di prima comparsa) con
   corde, tasti, dita 1–4, barré, X/O, posizione `Nfr`; dati da `data/guitar.json`
   (tombatossals/chords-db, MIT). Con capo i box sono trasposti all'indietro (forme relative al capo).
3. **Giro armonico per battuta**: griglia con numero battuta e accordo.
4. **Verifica Ultimate Guitar** (se trovata una versione): canzone, versione, rating/voti, URL,
   tonalità UG stimata dagli accordi, nostra stima, trasposizione migliore e accordi in comune.
5. **Appendice**: tablatura ASCII completa (una battuta per blocco, accordo in testa).

## Ambiente

Venv dedicato in `.venv` (Python 3.11, creato con `uv venv --python 3.11 .venv`):

```
uv pip install --python .venv/Scripts/python.exe basic-pitch librosa pretty_midi soundfile "numpy<2" "setuptools<81" reportlab
# opzionale, per le anteprime PNG dei PDF: pymupdf
```

Note: `numpy<2` serve perché basic-pitch 0.4 usa TensorFlow 2.14; `setuptools<81` perché
resampy (via librosa) importa `pkg_resources`.

## Uso

```
.venv\Scripts\python.exe pipeline.py "C:\percorso\brano.mp3" --title "Artista - Titolo" [opzioni]
```

Dall'URL YouTube / YouTube Music si usa lo script dello skill `guitar-me`
(`guitar_from_url.py`), che legge accordatura e capotasto dalla descrizione, scarica l'MP3,
lancia questa pipeline e pubblica il PDF.

| opzione | effetto |
|---|---|
| `--title "..."` | titolo del brano (intestazione PDF e nome file in libreria) |
| `--tuning SPEC` | preset (`standard`, `drop d`, `dadgad`, `open g`, `open d`, `open e`, `open c`, `drop c#/c/b`, `eb standard`, `d standard`, `c standard`) oppure 6 note `D-A-D-G-A-D` o 6 MIDI |
| `--capo N` | capotasto in tasti (tasti relativi al capo) |
| `--ug-query "..."` | cerca la versione Chords su Ultimate Guitar e la confronta (default: nessuna) |
| `--no-ug` | salta la verifica Ultimate Guitar |
| `--source-url URL` | URL sorgente nella riga info del PDF |
| `--work-dir DIR` | cartella di lavoro (default `output/<slug>`) |
| `--skip-transcribe` | riusa `notes.json` nella work dir |
| `--keep-work` | non cancellare la work dir |
| `--no-publish` | non copiare in `~/Music/sheets` né su Drive |
| `--no-tab` | niente appendice tab ASCII nel PDF |

Ultime righe dello stdout: `DRIVE: <remote o ->` e `RISULTATO: <pdf locale>`.

## Moduli

| file | ruolo |
|---|---|
| `transcribe.py` | Basic Pitch (note + MIDI); range di frequenze adattato all'accordatura |
| `tuning.py` | preset/accordature, parsing specifiche, etichette |
| `chords.py` | beat tracking, chroma dalle note, tonalità (Krumhansl), accordi per battuta (Viterbi) |
| `tabs.py` | beam search corda/tasto (span max 4 tasti, movimento mano minimo), tab ASCII |
| `ug.py` | mini-client Ultimate Guitar (stdlib): ricerca, scelta versione, accordi, confronto |
| `chordsheet.py` | generazione del PDF con reportlab (box diteggiature, giro, UG, appendice tab) |
| `publish.py` | copia il PDF in `~/Music/sheets` e su Drive via `rclone` (`voloirex:Music/sheets`) |
| `pipeline.py` | orchestrazione, cleanup work dir, output `RISULTATO`/`DRIVE` |
| `data/guitar.json` | database diteggiature chords-db (MIT) |

Step singoli: `transcribe.py <audio> <out>`, `chords.py <out>`, `tabs.py <out> [--tuning ...] [--capo N]`,
`chordsheet.py <out> --title "..." [--no-tab] [--source-url URL]`, `ug.py "<query>" --out <out> [--chords-json <out>/chords.json]`,
`publish.py` non ha CLI (usato da `pipeline.py`).

## Limiti noti

- Metro assunto 4/4: per 3/4 o 6/8 la griglia va corretta a mano.
- Accordatura standard EADGBE (o quella da `--tuning`); corde/fret con beam search di suonabilità.
- Basic Pitch è addestrato su strumenti singoli/isolati: su mix completi va prima isolata la
  chitarra (es. Demucs `htdemucs_6s`); su fingerstyle solista funziona bene.
- Gli accordi automatici sono una bozza (Viterbi a livello di battuta su chroma derivata dalle note,
  vocabolario maj/m/7/m7/maj7/dim): vanno riletti a orecchio. Il confronto Ultimate Guitar aiuta a
  capire se la stima è plausibile.
- La tab non ha ritmo esatto: è una trascrizione di iniziazione da verificare in Guitar
  Pro / TuxGuitar / MuseScore.
- I box sono in accordatura standard: con capo sono forme relative al capo; con accordature aperte
  vanno letti come forme standard trasposte, non come posizioni reali.
