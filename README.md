# guitar-me

Pipeline locale *audio → accordi → tablatura → un solo PDF*, pensata per costruire una libreria
di spartiti fatta **solo di PDF** in `~/Music/sheets` (locale) e `Music/sheets` su Google Drive.

```
MP3/WAV ──(Basic Pitch)──────────────────────> note                [work dir]
        ──(librosa beat + chroma dalle note + Viterbi)─> accordi per battuta
        ──(beam search corda/tasto + griglia 1/16)─> tablatura ASCII
        ──(Ultimate Guitar, opzionale)──────────> verifica accordi
        ──(DesignCraft + ReportLab + PyMuPDF)──> PDF di studio: mappa, TAB, box, testo, confronto
        ──(publish.py)─────────────────────────> ~/Music/sheets/<titolo>.pdf + Drive voloirex:Music/sheets
```

La work dir con i file intermedi (`notes.json`, `chords.json`, `tab.txt`, ...) viene cancellata alla
fine: il deliverable è solo il PDF. Con `--keep-work` resta per debug.

## Quaderno di studio A4

- **Mappa**: tonalità, tempo, metro, accordatura e capo. Clic su una riga per raggiungere la pagina relativa; “Mappa” in fondo torna all'indice. I tempi sulle TAB aprono il passaggio se è stato fornito il link YouTube.
- **Studio**: due battute per riga, fino a dodici per pagina. Accordo stimato, forma suggerita e sei corde stanno sempre insieme. In rame sono evidenziate le coppie corda/tasto riscontrate nella battuta, anche in arpeggio; il colore non prova che l'intero accordo venga suonato simultaneamente. “Forma guida” indica meno di due corde coincidenti. Nei box: 1–4 dita, x muta, o a vuoto, numero laterale primo tasto. Nella TAB: numeri di tasto, 0 a vuoto, cantino in alto.
- **Testo**: `--lyrics brano.lrc` (UTF-8, stessa esecuzione; es. `[00:12.30]Prima frase`). In mancanza dell'opzione viene cercato solo un .lrc con lo stesso nome dell'audio. Ingressi a livello di battuta, non sillabici. Righe estese, fuori durata e `--lyrics brano.txt` nel prontuario. Senza testo non compaiono righe inventate. Controllare l'anteprima prima di pubblicare: il testo entra nel PDF anche su Drive.
- **Prontuario**: forme riassuntive, confronto opzionale con Ultimate Guitar con ordine delle sezioni e trasposizione indicata, spazio per gli appunti. La versione UG non determina la scansione temporale della registrazione.

### Modello DesignCraft

Aprire `data/studio.designcraft` in DesignCraft. Le pagine 1, 2 e 3 sono le matrici per mappa, studio e prontuario. La pagina genitore contiene marchio e filetti. Esportare tutte e tre le pagine A4 in `data/studio.pdf` senza segni di taglio. Le scritte e i diagrammi dinamici sono disegnati da `chordsheet.py` sopra le matrici; se si muovono i riquadri adeguare anche le coordinate in punti. Nessun avvio dell'app per ogni brano.

Per **ricreare** le matrici originali con DesignCraft CLI 0.22.0 (sovrascrive le modifiche manuali):

```
designcraft-cli script data/studio.dcs --save data/studio.designcraft --export data/studio.pdf
.venv\Scripts\python.exe -m unittest -v test_studio
```

## Ambiente

Venv dedicato in `.venv` (Python 3.11, creato con `uv venv --python 3.11 .venv`):

```
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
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
| `--work-dir DIR` | conserva una cartella di lavoro esplicita (default temporaneo `output/<slug>`) |
| `--lyrics FILE` | testo locale .lrc o .txt |
| `--skip-transcribe` | riusa `notes.json` nella work dir |
| `--keep-work` | non cancellare la work dir |
| `--no-publish` | anteprima nella work dir conservata, senza pubblicare |
| `--no-tab` | ometti le pagine di studio |

Ultime righe dello stdout: `DRIVE: <remote o ->` e `RISULTATO: <pdf locale>`.

## Moduli

| file | ruolo |
|---|---|
| `transcribe.py` | Basic Pitch (note + MIDI); range di frequenze adattato all'accordatura |
| `tuning.py` | preset/accordature, parsing specifiche, etichette |
| `chords.py` | beat tracking, chroma dalle note, tonalità (Krumhansl), accordi per battuta (Viterbi) |
| `tabs.py` | beam search corda/tasto (span max 4 tasti, movimento mano minimo), tab ASCII |
| `ug.py` | mini-client Ultimate Guitar (stdlib): ricerca, scelta versione, accordi, confronto |
| `chordsheet.py` | modello DesignCraft, TAB da tab.json, forme da chords-db, LRC, UG |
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
- Le forme del database vengono trasposte per capo e accordature uniformemente ribassate. Con corde alterate singolarmente (es. Drop D o DADGAD) si mostra la TAB, non una forma standard errata.
