import sys
import os
import sqlite3
import wave
import math
import random
import colorsys
import subprocess
import threading
import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter
from scipy.io import wavfile as wav_io

from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                             QHBoxLayout, QPushButton, QFileDialog, 
                             QProgressBar, QLabel, QMessageBox, QSpinBox,
                             QGroupBox, QComboBox, QFormLayout, QListWidget, 
                             QListWidgetItem, QSplitter, QDialog, QDialogButtonBox,
                             QLineEdit, QCheckBox, QTabWidget)
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QThread
from PyQt6.QtGui import QColor
from pydub import AudioSegment
from PIL import Image

# --- 1. ENHANCED DATABASE MANAGEMENT ---
class DatabaseManager:
    def __init__(self, db_name="wav_library.db"):
        self.db_name = db_name
        self.init_db()

    def init_db(self):
        conn = sqlite3.connect(self.db_name)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wav_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT,
                filepath TEXT,
                duration REAL,
                sample_rate INTEGER,
                tags TEXT,
                folder_path TEXT
            )
        ''')
        conn.commit()
        conn.close()

    def clear_and_scan(self, root_folder, progress_callback=None):
        conn = sqlite3.connect(self.db_name)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM wav_files")
        conn.commit()
        
        count = 0
        for dirpath, dirnames, filenames in os.walk(root_folder):
            # Auto-tagging based on immediate parent folder name
            folder_name = os.path.basename(dirpath).lower()
            
            for filename in filenames:
                if filename.lower().endswith('.wav'):
                    full_path = os.path.join(dirpath, filename)
                    duration = 0.0; sr = 44100
                    try:
                        with wave.open(full_path, 'r') as w:
                            frames = w.getnframes(); sr = w.getframerate()
                            duration = frames / float(sr)
                    except: continue
                    
                    # Create tags string
                    tags = f"#{folder_name}"
                    # Add simple heuristic tags
                    if "kick" in filename.lower() or "snare" in filename.lower(): tags += " #drums"
                    if "pad" in filename.lower() or "synth" in filename.lower(): tags += " #melody"
                    if "bass" in filename.lower(): tags += " #bass"

                    cursor.execute(
                        "INSERT INTO wav_files (filename, filepath, duration, sample_rate, tags, folder_path) VALUES (?, ?, ?, ?, ?, ?)",
                        (filename, full_path, duration, sr, tags, dirpath)
                    )
                    count += 1
                    if progress_callback and count % 1000 == 0: progress_callback(count)
        
        conn.commit()
        conn.close()
        return count

    def search_files(self, query, tag_filter=None):
        conn = sqlite3.connect(self.db_name)
        cursor = conn.cursor()
        
        sql = "SELECT id, filename, filepath, duration, tags FROM wav_files WHERE filename LIKE ?"
        params = [f'%{query}%']
        
        if tag_filter:
            sql += " AND tags LIKE ?"
            params.append(f'%#{tag_filter}%')
            
        cursor.execute(sql, params)
        results = cursor.fetchall()
        conn.close()
        return results

    def get_random_files(self, count=1, tag_filter=None):
        conn = sqlite3.connect(self.db_name)
        cursor = conn.cursor()
        
        sql = "SELECT filepath FROM wav_files"
        params = []
        
        if tag_filter:
            sql += " WHERE tags LIKE ?"
            params.append(f'%#{tag_filter}%')
            
        sql += " ORDER BY RANDOM() LIMIT ?"
        params.append(count)
        
        cursor.execute(sql, params)
        results = [r[0] for r in cursor.fetchall()]
        conn.close()
        return results

    def get_stats(self):
        conn = sqlite3.connect(self.db_name)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*), SUM(duration) FROM wav_files")
        count, total_dur = cursor.fetchone()
        conn.close()
        return count, total_dur if total_dur else 0.0

# --- 2. WORKER THREADS ---
class ScannerThread(QThread):
    progress = pyqtSignal(int); finished = pyqtSignal(int)
    def __init__(self, folder_path): super().__init__(); self.folder_path = folder_path
    def run(self):
        db = DatabaseManager()
        count = db.clear_and_scan(self.folder_path, lambda c: self.progress.emit(c))
        self.finished.emit(count)

class WorkerSignals(QObject):
    progress = pyqtSignal(int); status = pyqtSignal(str); finished = pyqtSignal(str); error = pyqtSignal(str)

# --- 3. AUDIO ENGINE ---
class AudioEngine:
    @staticmethod
    def mix_and_analyze(track_data, fps):
        mixed_segment = None; sr = 44100
        for name, files in track_data.items():
            if not files: continue
            track_segment = AudioSegment.empty()
            for f in files:
                try: track_segment += AudioSegment.from_wav(f).set_channels(1).set_frame_rate(sr)
                except: pass
            if mixed_segment is None: mixed_segment = track_segment
            else: mixed_segment = mixed_segment.overlay(track_segment)
        
        if mixed_segment is None: return None, None, None
        samples = np.array(mixed_segment.get_array_of_samples()).astype(np.float32)
        max_val = np.max(np.abs(samples))
        if max_val > 0: samples /= max_val

        total_frames = int(len(samples) / sr * fps)
        samples_per_frame = int(sr / fps)
        bass_arr = np.zeros(total_frames); mid_arr = np.zeros(total_frames)
        high_arr = np.zeros(total_frames); centroid_arr = np.zeros(total_frames)

        for i in range(total_frames):
            start = i * samples_per_frame; end = start + samples_per_frame
            chunk = samples[start:end]
            if len(chunk) == 0: continue
            fft = np.abs(np.fft.rfft(chunk))
            freqs = np.fft.rfftfreq(len(chunk), 1.0/sr)
            def get_band_energy(l, h):
                m = (freqs >= l) & (freqs <= h)
                return np.sqrt(np.mean(fft[m]**2)) if np.any(m) else 0
            bass_arr[i] = min(1.0, get_band_energy(20, 250) * 5.0)
            mid_arr[i] = min(1.0, get_band_energy(250, 2000) * 5.0)
            high_arr[i] = min(1.0, get_band_energy(2000, 16000) * 5.0)
            magnitudes = fft
            if np.sum(magnitudes) > 0: centroid_arr[i] = np.sum(freqs * magnitudes) / np.sum(magnitudes)
        
        c_min, c_max = np.min(centroid_arr), np.max(centroid_arr)
        if c_max > c_min: centroid_arr = (centroid_arr - c_min) / (c_max - c_min)
        
        return samples, {'bass': bass_arr, 'mid': mid_arr, 'high': high_arr, 'centroid': centroid_arr}, sr

# --- 4. IMPROVED VISUALIZATION ENGINES ---

class CellularAutomataEngine:
    """ Kaleidoscope Mode: Symmetry + Trails """
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.grid = np.zeros((height, width, 3))
        self.kernel = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], dtype=float)
        self.trail = np.zeros((height, width, 3), dtype=np.float32)

    def step(self, bass, mid, high, centroid):
        # 1. Logic Update
        # Different birth rules for RGB channels based on frequency bands
        new_grid = np.zeros_like(self.grid)
        
        # Process Red (Bass)
        neighbors = signal.convolve2d(self.grid[:,:,0], self.kernel, mode='same', boundary='wrap')
        new_grid[:,:,0] = np.where((neighbors >= 3) & (neighbors <= 4), 1.0, 0.0)
        
        # Process Green (Mid)
        neighbors = signal.convolve2d(self.grid[:,:,1], self.kernel, mode='same', boundary='wrap')
        new_grid[:,:,1] = np.where((neighbors >= 3 + mid*2) & (neighbors <= 5), 1.0, 0.0)
        
        # Process Blue (High)
        neighbors = signal.convolve2d(self.grid[:,:,2], self.kernel, mode='same', boundary='wrap')
        new_grid[:,:,2] = np.where((neighbors >= 3) & (neighbors <= 4 + high*2), 1.0, 0.0)
        
        self.grid = new_grid
        
        # 2. Audio Events
        if bass > 0.6:
            # Spawn cross in center
            cx, cy = self.width//2, self.height//2
            size = int(50 + bass * 100)
            self.grid[cy-size:cy+size, cx-1:cx+1, 0] = 1.0 # Red vertical
            self.grid[cy-1:cy+1, cx-size:cx+size, 1] = 1.0 # Green horizontal
            
        if high > 0.5:
            # Random noise rain
            mask = np.random.random((self.height, self.width)) < 0.02
            self.grid[mask, 2] = 1.0

        # 3. Symmetry (Kaleidoscope)
        # Mirror left half to right half
        self.grid[:, self.width//2:] = np.fliplr(self.grid[:, :self.width//2])
        # Mirror top half to bottom half
        self.grid[self.height//2:, :] = np.flipud(self.grid[:self.height//2, :])

        # 4. Trails
        self.trail = self.trail * 0.85 + self.grid * 0.5

    def get_frame(self, t):
        # Color cycling
        h_shift = t * 0.1
        r = (np.sin(self.trail[:,:,0] * math.pi + h_shift) * 0.5 + 0.5)
        g = (np.sin(self.trail[:,:,1] * math.pi + h_shift + 2.0) * 0.5 + 0.5)
        b = (np.sin(self.trail[:,:,2] * math.pi + h_shift + 4.0) * 0.5 + 0.5)
        return (np.stack([r,g,b], axis=-1) * 255).astype(np.uint8)

class ReactionDiffusionEngine:
    """ Painterly Mode: Brush strokes + Dynamic Params """
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.U = np.ones((h, w)); self.V = np.zeros((h, w))
        self.kernel = np.array([[0.05,0.2,0.05],[0.2,-1,0.2],[0.05,0.2,0.05]])
        self.palette = np.array([[int(r*255), int(g*255), int(b*255)] for r,g,b in 
                                [colorsys.hsv_to_rgb((i/255.0*0.5+0.8)%1.0, 0.9, (i/255.0)**0.5) for i in range(256)]], dtype=np.uint8)

    def step(self, bass, mid, high, centroid):
        # Dynamic Parameters
        f = 0.055 + centroid * 0.02 # Feed (Brightness)
        k = 0.062 - bass * 0.01     # Kill (Pattern complexity)
        
        # Painting (Injection)
        if bass > 0.6 or mid > 0.7:
            # Draw random "brush strokes" (circles) of chemical V
            num_strokes = int(5 + bass * 20)
            for _ in range(num_strokes):
                x, y = random.randint(0, self.w-1), random.randint(0, self.h-1)
                r = random.randint(5, 20)
                yy, xx = np.ogrid[:self.h, :self.w]
                mask = (xx-x)**2 + (yy-y)**2 <= r**2
                self.U[mask] = 0.5
                self.V[mask] = 0.25

        # Simulation Step
        lap_u = signal.convolve2d(self.U, self.kernel, mode='same', boundary='wrap')
        lap_v = signal.convolve2d(self.V, self.kernel, mode='same', boundary='wrap')
        reaction = self.U * self.V * self.V
        self.U += 0.08 * lap_u - reaction + f * (1 - self.U)
        self.V += 0.04 * lap_v + reaction - (f + k) * self.V
        np.clip(self.U, 0, 1, out=self.U); np.clip(self.V, 0, 1, out=self.V)

    def get_frame(self):
        return self.palette[(self.V * 255).astype(np.uint8)]

class GlitchEngine:
    """ Digital Chaos: Persistence + VHS """
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.canvas = np.zeros((height, width, 3), dtype=np.uint8)
        self.base_color = np.array([0,0,0], dtype=np.uint8)

    def step(self, bass, mid, high, centroid):
        # Fade the canvas slowly (Light Painting)
        self.canvas = (self.canvas * 0.95).astype(np.uint8)
        
        # 1. Draw new abstract shapes based on audio
        if high > 0.2:
            # Random lines
            for _ in range(int(high * 10)):
                x1, y1 = random.randint(0, self.width), random.randint(0, self.height)
                x2, y2 = x1 + random.randint(-100, 100), y1 + random.randint(-100, 100)
                color = [random.randint(100,255), random.randint(0,100), random.randint(150,255)]
                # Draw using PIL then convert back? For speed, just fill pixels in bounding box
                # Simple approximation: draw diagonal dots
                for t in np.linspace(0, 1, 10):
                    px, py = int(x1 + (x2-x1)*t), int(y1 + (y2-y1)*t)
                    if 0 <= px < self.width and 0 <= py < self.height:
                        self.canvas[py, px] = color
        
        # 2. Block Displacement (Datamoshing)
        if bass > 0.5:
            num_blocks = int(bass * 10)
            for _ in range(num_blocks):
                bx, by = random.randint(0, self.width-50), random.randint(0, self.height-50)
                bw, bh = 50, 50
                dx = random.randint(-50, 50)
                block = self.canvas[by:by+bh, bx:bx+bw].copy()
                # Shift block
                self.canvas[by:by+bh, (bx+dx)%self.width:(bx+dx+bw)%self.width] = block

        # 3. Color Separation
        if mid > 0.5:
            shift = int(mid * 10)
            # Roll Red channel right, Blue channel left
            self.canvas[:,:,0] = np.roll(self.canvas[:,:,0], shift, axis=1)
            self.canvas[:,:,2] = np.roll(self.canvas[:,:,2], -shift, axis=1)

        # 4. Scanlines
        self.canvas[::2, :] = (self.canvas[::2, :] * 0.8).astype(np.uint8)

    def get_frame(self):
        return self.canvas

# --- 5. VIDEO GENERATOR THREAD ---
class VideoGeneratorThread(QThread):
    def __init__(self, track_data, output_path, resolution, fps, algorithm, show_vu, signals):
        super().__init__()
        self.track_data = track_data
        self.output_path = output_path
        self.resolution = resolution
        self.fps = fps
        self.algorithm = algorithm
        self.show_vu = show_vu
        self.signals = signals
        self.is_cancelled = False

    def cancel(self): self.is_cancelled = True

    def run(self):
        try:
            self.signals.status.emit("Analyzing Audio...")
            mixed_audio, features, sr = AudioEngine.mix_and_analyze(self.track_data, self.fps)
            if mixed_audio is None: self.signals.error.emit("No audio files found."); return

            total_frames = len(features['bass'])
            w, h = self.resolution
            
            temp_wav = "temp_mix.wav"
            wav_io.write(temp_wav, sr, (mixed_audio * 32767).astype(np.int16))
            
            cmd = ['ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',
                   '-s', f'{w}x{h}', '-pix_fmt', 'rgb24', '-r', str(self.fps),
                   '-i', '-', '-i', temp_wav,
                   '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
                   '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', self.output_path]
            
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            
            engine = None
            if self.algorithm == 'Cellular Automata': engine = CellularAutomataEngine(w, h)
            elif self.algorithm == 'Reaction Diffusion': engine = ReactionDiffusionEngine(w, h)
            else: engine = GlitchEngine(w, h)

            self.signals.status.emit("Rendering Frames...")
            
            for i in range(total_frames):
                if self.is_cancelled: proc.terminate(); break
                bass, mid, high, cent = features['bass'][i], features['mid'][i], features['high'][i], features['centroid'][i]
                
                engine.step(bass, mid, high, cent)
                frame = engine.get_frame(i/self.fps)
                
                if self.show_vu:
                    bar_w = 20
                    frame[h-10-int(bass*(h-20)):h-10, 10:10+bar_w] = [255, 0, 0]
                    frame[h-10-int(mid*(h-20)):h-10, 35:35+bar_w] = [0, 255, 0]
                    frame[h-10-int(high*(h-20)):h-10, 60:60+bar_w] = [0, 0, 255]
                
                try: proc.stdin.write(frame.tobytes())
                except BrokenPipeError: self.signals.error.emit(proc.stderr.read().decode()); return
                    
                if i % 20 == 0: self.signals.progress.emit(int((i/total_frames)*100))
            
            proc.stdin.close(); proc.wait()
            if os.path.exists(temp_wav): os.remove(temp_wav)
            if not self.is_cancelled: self.signals.finished.emit(self.output_path)
            else: self.signals.status.emit("Cancelled.")
            
        except Exception as e: self.signals.error.emit(str(e))

# --- 6. UI COMPONENTS ---
class DatabaseSelectorDialog(QDialog):
    def __init__(self, db_manager, parent=None):
        super().__init__(parent)
        self.db = db_manager
        self.setWindowTitle("Database Explorer")
        self.resize(700, 500)
        layout = QVBoxLayout(self)

        # Filters
        filter_layout = QHBoxLayout()
        self.search_input = QLineEdit(); self.search_input.setPlaceholderText("Search name...")
        self.search_input.textChanged.connect(self.update_list)
        self.tag_input = QLineEdit(); self.tag_input.setPlaceholderText("Filter tag (e.g. drums)")
        self.tag_input.textChanged.connect(self.update_list)
        filter_layout.addWidget(QLabel("Search:")); filter_layout.addWidget(self.search_input)
        filter_layout.addWidget(QLabel("Tag:")); filter_layout.addWidget(self.tag_input)
        layout.addLayout(filter_layout)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        layout.addWidget(self.list_widget)

        self.lbl_info = QLabel("Selected: 0 files (0.0s)")
        layout.addWidget(self.lbl_info)
        self.list_widget.itemSelectionChanged.connect(self.update_info)

        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btn_box.accepted.connect(self.accept); btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)
        
        # Randomize button inside dialog
        self.btn_random = QPushButton("Pick 5 Random")
        btn_box.addButton(self.btn_random, QDialogButtonBox.ButtonRole.ActionRole)
        self.btn_random.clicked.connect(self.pick_random)
        
        self.update_list()

    def update_list(self):
        self.list_widget.clear()
        query = self.search_input.text()
        tag = self.tag_input.text()
        files = self.db.search_files(query, tag if tag else None)
        for id, name, path, dur, tags in files:
            item = QListWidgetItem(f"{name} ({dur:.1f}s) [{tags}]")
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.list_widget.addItem(item)

    def update_info(self):
        items = self.list_widget.selectedItems()
        count = len(items)
        # We can't calc duration easily without DB query here, skipping for brevity
        self.lbl_info.setText(f"Selected: {count} files")

    def pick_random(self):
        self.list_widget.clearSelection()
        count = self.list_widget.count()
        if count == 0: return
        indices = random.sample(range(count), min(5, count))
        for i in indices:
            self.list_widget.item(i).setSelected(True)

    def get_selected_files(self):
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.list_widget.selectedItems()]

class TrackEditor(QWidget):
    def __init__(self, db_manager):
        super().__init__()
        self.db = db_manager
        self.tracks = {}
        self.init_ui()
        
    def init_ui(self):
        layout = QHBoxLayout(self)
        
        # Left: Tracks
        track_panel = QWidget()
        track_layout = QVBoxLayout(track_panel)
        track_layout.setContentsMargins(0,0,0,0)
        
        self.track_list = QListWidget()
        self.btn_add_track = QPushButton("Add Track")
        self.btn_del_track = QPushButton("Remove Track")
        
        track_layout.addWidget(QLabel("Audio Tracks:"))
        track_layout.addWidget(self.track_list)
        track_layout.addWidget(self.btn_add_track)
        track_layout.addWidget(self.btn_del_track)
        
        # Right: Files
        file_panel = QWidget()
        file_layout = QVBoxLayout(file_panel)
        file_layout.setContentsMargins(0,0,0,0)
        
        self.file_list = QListWidget()
        self.btn_add_file = QPushButton("Add from Database")
        self.btn_random_file = QPushButton("Randomize Selection")
        self.btn_del_file = QPushButton("Remove File")
        self.lbl_track_dur = QLabel("Duration: 0s")
        
        file_layout.addWidget(QLabel("Files in Selected Track:"))
        file_layout.addWidget(self.file_list)
        file_layout.addWidget(self.lbl_track_dur)
        file_layout.addWidget(self.btn_add_file)
        file_layout.addWidget(self.btn_random_file)
        file_layout.addWidget(self.btn_del_file)
        
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(track_panel)
        splitter.addWidget(file_panel)
        layout.addWidget(splitter)
        
        # Connections
        self.btn_add_track.clicked.connect(self.add_track)
        self.btn_del_track.clicked.connect(self.del_track)
        self.btn_add_file.clicked.connect(self.add_files)
        self.btn_random_file.clicked.connect(self.randomize_files)
        self.btn_del_file.clicked.connect(self.del_file)
        self.track_list.currentRowChanged.connect(self.update_file_list)
        
        self.add_track(name="Track 1 (Bass/Red)")
        self.add_track(name="Track 2 (Mid/Green)")
        self.add_track(name="Track 3 (High/Blue)")
        
    def add_track(self, name=None):
        if not name: name = f"Track {len(self.tracks)+1}"
        item = QListWidgetItem(name)
        item.setForeground(QColor("white"))
        self.track_list.addItem(item)
        self.tracks[name] = []
        self.track_list.setCurrentRow(self.track_list.count()-1)
        
    def del_track(self):
        row = self.track_list.currentRow()
        if row < 0: return
        item = self.track_list.takeItem(row)
        if item.text() in self.tracks: del self.tracks[item.text()]
            
    def add_files(self):
        row = self.track_list.currentRow()
        if row < 0: return
        track_name = self.track_list.item(row).text()
        
        dlg = DatabaseSelectorDialog(self.db, self)
        if dlg.exec():
            files = dlg.get_selected_files()
            for f in files:
                self.file_list.addItem(os.path.basename(f))
                self.tracks[track_name].append(f)
            
    def randomize_files(self):
        row = self.track_list.currentRow()
        if row < 0: return
        track_name = self.track_list.item(row).text()
        
        # Try to pick relevant files based on track name
        tag = None
        if "Bass" in track_name: tag = "bass"
        elif "Mid" in track_name: tag = "melody"
        elif "High" in track_name: tag = "drums" # Often drums have high freq transients
        
        files = self.db.get_random_files(3, tag_filter=tag)
        if not files: files = self.db.get_random_files(3) # Fallback
        
        self.file_list.clear()
        self.tracks[track_name] = files
        for f in files:
            self.file_list.addItem(os.path.basename(f))
            
    def del_file(self):
        row = self.file_list.currentRow()
        track_row = self.track_list.currentRow()
        if row < 0 or track_row < 0: return
        track_name = self.track_list.item(track_row).text()
        self.file_list.takeItem(row)
        del self.tracks[track_name][row]
            
    def update_file_list(self, row):
        self.file_list.clear()
        if row < 0: return
        track_name = self.track_list.item(row).text()
        for f in self.tracks.get(track_name, []):
            self.file_list.addItem(os.path.basename(f))

    def get_data(self):
        return self.tracks

# --- 7. MAIN WINDOW ---
class IntegratedApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ultimate Psychedelic Video Generator")
        self.resize(900, 650)
        
        self.db = DatabaseManager()
        self.signals = WorkerSignals()
        self.signals.progress.connect(self.update_progress)
        self.signals.status.connect(self.update_status)
        self.signals.finished.connect(self.on_finished)
        self.signals.error.connect(self.on_error)
        
        self.worker = None
        self.init_ui()

    def init_ui(self):
        w = QWidget()
        self.setCentralWidget(w)
        layout = QVBoxLayout(w)

        # 1. DB Controls
        db_group = QGroupBox("Library")
        db_layout = QHBoxLayout(db_group)
        self.btn_scan = QPushButton("Scan Folder")
        self.lbl_db_status = QLabel("Library: 0 files")
        db_layout.addWidget(self.btn_scan)
        db_layout.addWidget(self.lbl_db_status)
        layout.addWidget(db_group)

        # 2. Track Editor
        self.track_editor = TrackEditor(self.db)
        layout.addWidget(self.track_editor)

        # 3. Settings
        grp_set = QGroupBox("Settings")
        form = QFormLayout(grp_set)
        self.combo_res = QComboBox()
        self.combo_res.addItems(["1280x720", "1920x1080"])
        self.combo_algo = QComboBox()
        self.combo_algo.addItems(["Cellular Automata", "Reaction Diffusion", "Glitch Art"])
        self.spin_fps = QSpinBox(); self.spin_fps.setRange(20, 60); self.spin_fps.setValue(30)
        self.chk_vu = QCheckBox("Show VU Meter")
        
        form.addRow("Resolution:", self.combo_res)
        form.addRow("Algorithm:", self.combo_algo)
        form.addRow("FPS:", self.spin_fps)
        form.addRow("Overlay:", self.chk_vu)
        layout.addWidget(grp_set)

        # 4. Render Controls
        h_btns = QHBoxLayout()
        self.btn_render = QPushButton("RENDER VIDEO")
        self.btn_render.setStyleSheet("background-color: #8e44ad; color: white; font-weight: bold; padding: 15px;")
        
        self.btn_lucky = QPushButton("I'm Feeling Lucky")
        self.btn_lucky.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold; padding: 15px;")
        
        self.btn_cancel = QPushButton("CANCEL")
        self.btn_cancel.setEnabled(False); self.btn_cancel.setStyleSheet("background-color: #c0392b; color: white;")
        
        h_btns.addWidget(self.btn_render)
        h_btns.addWidget(self.btn_lucky)
        h_btns.addWidget(self.btn_cancel)
        layout.addLayout(h_btns)

        # 5. Progress
        self.pbar = QProgressBar()
        self.status = QLabel("Ready.")
        layout.addWidget(self.pbar)
        layout.addWidget(self.status)

        # Connections
        self.btn_scan.clicked.connect(self.start_scan)
        self.btn_render.clicked.connect(self.start_gen)
        self.btn_lucky.clicked.connect(self.lucky_gen)
        self.btn_cancel.clicked.connect(self.cancel_gen)

    def start_scan(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Root Folder")
        if folder:
            self.btn_scan.setEnabled(False)
            self.status.setText("Scanning library...")
            self.scanner_thread = ScannerThread(folder)
            self.scanner_thread.progress.connect(lambda c: self.status.setText(f"Scanning... {c} files"))
            self.scanner_thread.finished.connect(self.on_scan_finished)
            self.scanner_thread.start()

    def on_scan_finished(self, count):
        self.lbl_db_status.setText(f"Library: {count} files")
        self.status.setText("Scan complete.")
        self.btn_scan.setEnabled(True)

    def start_gen(self, lucky_mode=False):
        data = self.track_editor.get_data()
        
        if not lucky_mode:
            data = {k:v for k,v in data.items() if v}
            if not data:
                QMessageBox.warning(self, "Error", "Please add audio files or use 'I'm Feeling Lucky'.")
                return
            save_path, _ = QFileDialog.getSaveFileName(self, "Save MP4", "", "MP4 (*.mp4)")
            if not save_path: return
        else:
            save_path = "lucky_output.mp4"
            # Randomize everything
            algo = random.choice(["Cellular Automata", "Reaction Diffusion", "Glitch Art"])
            self.combo_algo.setCurrentText(algo)
            
            # Randomize files in tracks
            self.status.setText("Randomizing files...")
            for i in range(self.track_editor.track_list.count()):
                self.track_editor.track_list.setCurrentRow(i)
                self.track_editor.randomize_files()
            
            data = self.track_editor.get_data()

        w, h = map(int, self.combo_res.currentText().split('x'))
        algo = self.combo_algo.currentText()
        
        self.pbar.setValue(0)
        self.set_ui_enabled(False)
        
        self.worker = VideoGeneratorThread(data, save_path, (w,h), self.spin_fps.value(), algo, self.chk_vu.isChecked(), self.signals)
        self.worker.start()

    def lucky_gen(self):
        self.start_gen(lucky_mode=True)

    def cancel_gen(self):
        if self.worker: self.worker.cancel()
            
    def set_ui_enabled(self, state):
        self.btn_render.setEnabled(state)
        self.btn_lucky.setEnabled(state)
        self.btn_cancel.setEnabled(not state)
        self.btn_scan.setEnabled(state)

    def update_progress(self, v): self.pbar.setValue(v)
    def update_status(self, s): self.status.setText(s)
    def on_error(self, m): 
        QMessageBox.critical(self, "Error", m); self.status.setText("Error")
        self.set_ui_enabled(True)
    def on_finished(self, p): 
        QMessageBox.information(self, "Done", f"Saved to {p}")
        self.set_ui_enabled(True)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = IntegratedApp()
    window.show()
    sys.exit(app.exec())