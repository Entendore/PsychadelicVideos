# video_worker.py
import subprocess
import numpy as np
from scipy.io import wavfile
from PyQt6.QtCore import QObject, pyqtSignal
from visualizer import Visualizer

class WorkerSignals(QObject):
    progress = pyqtSignal(int)
    status = pyqtSignal(str)
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

class VideoGeneratorWorker(QObject):
    signals = WorkerSignals()
    
    def __init__(self, audio_path, output_path, resolution, fps, mode, bg_color, primary_color):
        super().__init__()
        self.audio_path = audio_path
        self.output_path = output_path
        self.resolution = resolution
        self.fps = fps
        self.mode = mode
        self.bg_color = bg_color
        self.primary_color = primary_color
        self._is_running = True

    def stop(self):
        self._is_running = False

    def run(self):
        try:
            self.signals.status.emit("Reading Audio...")
            sample_rate, audio_data = wavfile.read(self.audio_path)
            
            # Convert to mono float
            if len(audio_data.shape) > 1: audio_data = np.mean(audio_data, axis=1)
            if audio_data.dtype == np.int16: audio_data = audio_data.astype(np.float32) / 32768.0
            elif audio_data.dtype == np.int32: audio_data = audio_data.astype(np.float32) / 2147483648.0
            
            w, h = self.resolution
            total_duration = len(audio_data) / sample_rate
            total_frames = int(total_duration * self.fps)
            
            command = [
                'ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',
                '-s', f'{w}x{h}', '-pix_fmt', 'rgb24', '-r', str(self.fps),
                '-i', '-', '-i', self.audio_path,
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
                '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', self.output_path
            ]
            
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            
            visualizer = Visualizer(width=w, height=h, fps=self.fps, 
                                    bg_color=self.bg_color, primary_color=self.primary_color)
            visualizer.mode = self.mode
            
            samples_per_frame = int(sample_rate / self.fps)
            self.signals.status.emit("Rendering frames...")
            
            for i in range(total_frames):
                if not self._is_running:
                    process.terminate()
                    return

                start_sample = int(i * samples_per_frame)
                chunk = audio_data[start_sample : start_sample + samples_per_frame]
                img = visualizer.generate_frame(chunk, sample_rate, i)
                
                try:
                    process.stdin.write(img.tobytes())
                except BrokenPipeError:
                    self.signals.error.emit(process.stderr.read().decode())
                    return

                if i % 10 == 0:
                    self.signals.progress.emit(int((i / total_frames) * 100))

            process.stdin.close()
            process.wait()
            self.signals.finished.emit(self.output_path)
            
        except Exception as e:
            self.signals.error.emit(str(e))