# audio_engine.py
from pydub import AudioSegment
from models import ProjectTrack

class AudioEngine:
    @staticmethod
    def render_project(tracks, output_path):
        """
        Renders a list of ProjectTrack objects into a single WAV file.
        Handles Mixing, Muting, Soloing, Volume, and Panning.
        """
        try:
            # 1. Determine Solo State
            any_solo = any(t.solo for t in tracks if t.clips)
            
            # 2. Calculate maximum duration needed
            max_duration_ms = 0
            for track in tracks:
                if not track.clips:
                    continue
                # Skip muted tracks, or non-solo tracks if solo is active
                if track.mute or (any_solo and not track.solo):
                    continue
                
                for clip in track.clips:
                    try:
                        seg = AudioSegment.from_wav(clip['path'])
                        clip_end = clip['start_ms'] + len(seg)
                        if clip_end > max_duration_ms:
                            max_duration_ms = clip_end
                    except Exception as e:
                        print(f"Error reading duration for {clip['path']}: {e}")

            if max_duration_ms == 0:
                raise ValueError("No valid audio content to render.")

            # 3. Create Master Bus (Silent base)
            master = AudioSegment.silent(duration=max_duration_ms)

            # 4. Mix Tracks
            for track in tracks:
                if not track.clips:
                    continue
                if track.mute or (any_solo and not track.solo):
                    continue

                # Create a bus for this specific track
                track_layer = AudioSegment.silent(duration=max_duration_ms)

                for clip in track.clips:
                    try:
                        seg = AudioSegment.from_wav(clip['path'])
                        # Apply Track Volume
                        if track.volume_db != 0:
                            seg = seg + track.volume_db
                        
                        # Add clip to track layer at specific offset
                        track_layer = track_layer.overlay(seg, position=int(clip['start_ms']))
                    except Exception as e:
                        print(f"Error processing clip {clip['path']}: {e}")

                # Apply Track Panning
                if track.pan != 0.0:
                    track_layer = track_layer.pan(track.pan)

                # Overlay track layer onto master
                master = master.overlay(track_layer)

            # 5. Normalize and Export
            master = master.normalize()
            master.export(output_path, format="wav")
            return output_path

        except Exception as e:
            raise RuntimeError(f"Rendering Error: {str(e)}")