# models.py
import os

class ProjectTrack:
    def __init__(self, name="Track"):
        self.name = name
        self.clips = []  # List of dicts: {'path': str, 'start_ms': int, 'name': str}
        self.volume_db = 0.0
        self.pan = 0.0   # -1.0 (Left) to 1.0 (Right)
        self.mute = False
        self.solo = False

    def add_clip(self, filepath, start_ms=0):
        self.clips.append({
            'path': filepath,
            'name': os.path.basename(filepath),
            'start_ms': start_ms
        })

    def remove_clip(self, index):
        if 0 <= index < len(self.clips):
            self.clips.pop(index)