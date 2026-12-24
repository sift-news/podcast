# Sift: Short Daily News Briefing

Makes a three-minute podcast episode each day from the public Sift audio briefing and lists it in `feed.xml`.
Each episode is checked by listening to it with speech recognition. If a check fails, that day is skipped.

- `run.py` runs everything, `pick.py` chooses the stories, `audio.py` cuts and checks the audio
- `state.json` lists the published and skipped days
- `.github/workflows/daily.yml` runs it, `test.yml` tries it on older days without publishing
