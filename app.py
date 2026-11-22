# main.py
import sys
import os
import subprocess
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                             QHBoxLayout, QListWidget, QPushButton, QFileDialog, 
                             QGroupBox, QProgressBar, QLabel, 
                             QMessageBox, QComboBox, QListWidgetItem,
                             QColorDialog, QDoubleSpinBox, QSlider, QCheckBox,
                             QScrollArea)
from PyQt6.QtCore import Qt, QThread
from PyQt6.QtGui import QColor

# Local Imports
from models import ProjectTrack
from audio_engine import AudioEngine
from video_worker import VideoGeneratorWorker

class TrackWidget(QGroupBox):
    """Widget representing a single Track in the project."""
    def __init__(self, track_data, on_change_callback, parent=None):
        super().__init__(track_data.name, parent)
        self.track_data = track_data
        self.on_change = on_change_callback # Callback to notify main app of changes
        self.setup_ui()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        
        # Controls Row
        ctrl_layout = QHBoxLayout()
        
        self.chk_mute = QCheckBox("M")
        self.chk_solo = QCheckBox("S")
        self.chk_mute.setToolTip("Mute Track")
        self.chk_solo.setToolTip("Solo Track")
        self.chk_mute.setChecked(self.track_data.mute)
        self.chk_solo.setChecked(self.track_data.solo)
        
        self.chk_mute.stateChanged.connect(self.update_data)
        self.chk_solo.stateChanged.connect(self.update_data)
        
        # Volume
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(-20, 6) # dB
        self.vol_slider.setValue(int(self.track_data.volume_db))
        self.vol_slider.setFixedWidth(80)
        self.vol_slider.valueChanged.connect(self.update_data)
        
        # Pan
        self.pan_slider = QSlider(Qt.Orientation.Horizontal)
        self.pan_slider.setRange(-10, 10)
        self.pan_slider.setValue(int(self.track_data.pan * 10))
        self.pan_slider.setFixedWidth(60)
        self.pan_slider.valueChanged.connect(self.update_data)
        
        ctrl_layout.addWidget(self.chk_mute)
        ctrl_layout.addWidget(self.chk_solo)
        ctrl_layout.addWidget(QLabel("Vol:"))
        ctrl_layout.addWidget(self.vol_slider)
        ctrl_layout.addWidget(QLabel("Pan:"))
        ctrl_layout.addWidget(self.pan_slider)
        ctrl_layout.addStretch()
        
        main_layout.addLayout(ctrl_layout)
        
        # Clips List
        self.list_clips = QListWidget()
        self.list_clips.setAcceptDrops(True)
        self.list_clips.setDragDropMode(QListWidget.DragDropMode.DropOnly)
        self.list_clips.dropEvent = self.drop_event
        self.refresh_clips()
        main_layout.addWidget(self.list_clips)
        
        # Clip Controls
        clip_btn_layout = QHBoxLayout()
        self.btn_add = QPushButton("Add WAV")
        self.btn_del = QPushButton("Remove")
        self.btn_offset = QPushButton("Set Offset")
        
        self.btn_add.clicked.connect(self.add_clip_dialog)
        self.btn_del.clicked.connect(self.remove_clip)
        self.btn_offset.clicked.connect(self.set_offset_dialog)
        
        clip_btn_layout.addWidget(self.btn_add)
        clip_btn_layout.addWidget(self.btn_del)
        clip_btn_layout.addWidget(self.btn_offset)
        main_layout.addLayout(clip_btn_layout)

    def update_data(self):
        self.track_data.mute = self.chk_mute.isChecked()
        self.track_data.solo = self.chk_solo.isChecked()
        self.track_data.volume_db = self.vol_slider.value()
        self.track_data.pan = self.pan_slider.value() / 10.0
        self.on_change() # Notify main app

    def refresh_clips(self):
        self.list_clips.clear()
        for clip in self.track_data.clips:
            self.list_clips.addItem(f"[{clip['start_ms']}ms] {clip['name']}")

    def add_clip_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add WAV Clip", "", "WAV Files (*.wav)")
        for f in files:
            self.track_data.add_clip(f)
        self.refresh_clips()
        self.on_change()

    def remove_clip(self):
        row = self.list_clips.currentRow()
        if row >= 0:
            self.track_data.remove_clip(row)
            self.refresh_clips()
            self.on_change()

    def set_offset_dialog(self):
        row = self.list_clips.currentRow()
        if row < 0: return
        from PyQt6.QtWidgets import QInputDialog
        val, ok = QInputDialog.getInt(self, "Set Start Offset", "Start Time (ms):", 
                                      value=self.track_data.clips[row]['start_ms'], min=0, max=3600000)
        if ok:
            self.track_data.clips[row]['start_ms'] = val
            self.refresh_clips()
            self.on_change()

    def drop_event(self, event):
        mime_data = event.mimeData()
        if mime_data.hasUrls():
            for url in mime_data.urls():
                file_path = url.toLocalFile()
                if file_path.lower().endswith('.wav'):
                    self.track_data.add_clip(file_path)
            self.refresh_clips()
            self.on_change()
        event.acceptProposedAction()

class AudioVisualizerApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Multi-Track WAV Visualizer Studio")
        self.setGeometry(100, 100, 1000, 800)
        
        if not self.check_ffmpeg():
            QMessageBox.critical(self, "Error", "FFmpeg not found. Please install FFmpeg.")
            sys.exit(1)

        self.tracks = []
        self.worker_thread = None
        self.worker_obj = None
        
        self.bg_color = (0, 0, 0)
        self.bar_color = (0, 200, 255)
        
        self.init_ui()
        self.add_track() # Start with one track

    def check_ffmpeg(self):
        try:
            subprocess.run(['ffmpeg', '-version'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return True
        except FileNotFoundError:
            return False

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout(main_widget)
        
        # 1. Project Area (Scrollable Tracks)
        self.scroll_area = QScrollArea()
        self.scroll_widget = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_widget)
        self.scroll_layout.addStretch()
        self.scroll_area.setWidget(self.scroll_widget)
        self.scroll_area.setWidgetResizable(True)
        layout.addWidget(self.scroll_area)

        # Add Track Button
        self.btn_add_track = QPushButton("+ Add New Track")
        self.btn_add_track.clicked.connect(self.add_track)
        layout.addWidget(self.btn_add_track)

        # 2. Global Settings Group
        settings_group = QGroupBox("Global Settings")
        settings_layout = QHBoxLayout(settings_group)
        
        # Visualization Mode
        settings_layout.addWidget(QLabel("Visual Style:"))
        self.combo_style = QComboBox()
        self.combo_style.addItems(["Standard Bars", "Psychedelic", "Cellular Automata"])
        settings_layout.addWidget(self.combo_style)
        
        # Colors
        self.btn_bg_color = QPushButton("BG Color")
        self.btn_bar_color = QPushButton("Bar Color")
        self.btn_bg_color.clicked.connect(self.pick_bg_color)
        self.btn_bar_color.clicked.connect(self.pick_bar_color)
        settings_layout.addWidget(self.btn_bg_color)
        settings_layout.addWidget(self.btn_bar_color)
        
        # Resolution
        settings_layout.addWidget(QLabel("Res:"))
        self.combo_res = QComboBox()
        self.combo_res.addItems(["1280x720", "1920x1080", "800x600"])
        settings_layout.addWidget(self.combo_res)
        
        layout.addWidget(settings_group)

        # 3. Action Buttons
        action_layout = QHBoxLayout()
        self.btn_render_audio = QPushButton("Render Audio Project (Mix)")
        self.btn_gen_video = QPushButton("Generate Visualization Video")
        
        self.btn_render_audio.clicked.connect(self.render_audio)
        self.btn_gen_video.clicked.connect(self.start_video_generation)
        
        action_layout.addWidget(self.btn_render_audio)
        action_layout.addWidget(self.btn_gen_video)
        layout.addLayout(action_layout)

        # 4. Status
        self.progress_bar = QProgressBar()
        self.status_label = QLabel("Ready")
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.status_label)

    def add_track(self):
        track_count = len(self.tracks) + 1
        new_track = ProjectTrack(name=f"Track {track_count}")
        self.tracks.append(new_track)
        
        # Create UI Widget
        widget = TrackWidget(new_track, self.on_project_change)
        # Insert before the stretch
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, widget)

    def on_project_change(self):
        """Called when any track changes."""
        pass # Could implement auto-save or dirty flag here

    def pick_bg_color(self):
        color = QColorDialog.getColor()
        if color.isValid(): self.bg_color = (color.red(), color.green(), color.blue())

    def pick_bar_color(self):
        color = QColorDialog.getColor()
        if color.isValid(): self.bar_color = (color.red(), color.green(), color.blue())

    def render_audio(self):
        save_path, _ = QFileDialog.getSaveFileName(self, "Save Mixed WAV", "", "WAV Files (*.wav)")
        if not save_path: return
        
        try:
            self.status_label.setText("Rendering audio mix...")
            QApplication.processEvents()
            AudioEngine.render_project(self.tracks, save_path)
            QMessageBox.information(self, "Success", f"Mixed audio saved to:\n{save_path}")
            self.status_label.setText("Ready")
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            self.status_label.setText("Error")

    def start_video_generation(self):
        # Ask to use existing or render new
        msg = QMessageBox(self)
        msg.setWindowTitle("Input Source")
        msg.setText("Use an existing WAV file or render the current project mix?")
        btn1 = msg.addButton("Render Current Project", QMessageBox.ButtonRole.AcceptRole)
        btn2 = msg.addButton("Use Existing WAV File", QMessageBox.ButtonRole.RejectRole)
        msg.exec()
        
        audio_path = ""
        if msg.clickedButton() == btn1:
            # Render temp
            import tempfile
            temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            audio_path = temp.name
            temp.close()
            try:
                self.status_label.setText("Rendering audio mix...")
                AudioEngine.render_project(self.tracks, audio_path)
            except Exception as e:
                QMessageBox.critical(self, "Audio Error", str(e))
                return
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Select Audio File", "", "WAV Files (*.wav)")
            if not path: return
            audio_path = path

        save_path, _ = QFileDialog.getSaveFileName(self, "Save MP4", "", "MP4 Files (*.mp4)")
        if not save_path: return
            
        res_str = self.combo_res.currentText()
        w, h = map(int, res_str.split('x'))
        fps = 30
        
        mode_idx = self.combo_style.currentIndex()
        modes = ["Standard", "Psychedelic", "Cellular"]
        selected_mode = modes[mode_idx]
        
        self.progress_bar.setValue(0)
        self.status_label.setText("Initializing Video Worker...")
        
        self.thread = QThread()
        self.worker = VideoGeneratorWorker(
            audio_path, save_path, (w, h), fps, selected_mode, 
            self.bg_color, self.bar_color
        )
        self.worker.moveToThread(self.thread)
        
        self.thread.started.connect(self.worker.run)
        self.worker.signals.progress.connect(self.progress_bar.setValue)
        self.worker.signals.status.connect(self.status_label.setText)
        self.worker.signals.finished.connect(self.on_finished)
        self.worker.signals.error.connect(lambda m: QMessageBox.critical(self, "Error", m))
        self.worker.signals.finished.connect(self.thread.quit)
        self.worker.signals.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        
        self.thread.start()

    def on_finished(self, path):
        QMessageBox.information(self, "Done", f"Video created:\n{path}")
        self.status_label.setText("Ready")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = AudioVisualizerApp()
    window.show()
    sys.exit(app.exec())