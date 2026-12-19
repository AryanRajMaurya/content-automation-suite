"""BPM / beat detection with librosa (from InstaPoster/tools.py)."""


def get_bpm_and_beat_times(audio_path):
    """Return (tempo_bpm, [beat timestamps in seconds]) for an audio file."""
    import librosa

    y, sr = librosa.load(audio_path, sr=None)
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
    beat_times = librosa.frames_to_time(beats, sr=sr)
    return float(tempo), beat_times.tolist()


def detect_beats(audio_path):
    """Return just the beat timestamps (seconds)."""
    return get_bpm_and_beat_times(audio_path)[1]


def beat_intervals(beat_times, duration, beats_per_image=4):
    """Group beats into image-change intervals covering [0, duration].

    Every `beats_per_image` beats starts a new image; the final interval
    always extends to the full audio duration.
    """
    beats_per_image = max(1, int(beats_per_image))
    usable = [b for b in beat_times if 0 <= b < duration]
    if not usable:
        return [(0.0, duration)]
    intervals = []
    for i in range(0, len(usable), beats_per_image):
        start = usable[i]
        end = (
            usable[i + beats_per_image]
            if i + beats_per_image < len(usable)
            else duration
        )
        if end > start:
            intervals.append((start, end))
    if not intervals:
        return [(0.0, duration)]
    if intervals[0][0] > 0:
        intervals.insert(0, (0.0, intervals[0][0]))
    if intervals[-1][1] < duration:
        intervals.append((intervals[-1][1], duration))
    return intervals
