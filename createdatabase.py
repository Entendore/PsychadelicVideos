import os
import sys
import sqlite3
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QPushButton, 
                             QLabel, QFileDialog, QMessageBox, QProgressBar)

class WavDatabaseApp(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WAV File Database Creator")
        self.resize(400, 250)
        self.init_ui()
        
    def init_ui(self):
        layout = QVBoxLayout()
        
        # Label for instructions
        self.label = QLabel("Select a root folder to scan for .wav files.")
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        
        # Progress Bar (Hidden initially)
        self.progressBar = QProgressBar()
        self.progressBar.setRange(0, 1) # Default: Normal look (empty)
        layout.addWidget(self.progressBar)
        
        # Status Label
        self.status_label = QLabel("Status: Idle")
        layout.addWidget(self.status_label)
        
        # Select Folder Button
        self.btn_select = QPushButton("Select Root Folder")
        self.btn_select.clicked.connect(self.process_folder)
        layout.addWidget(self.btn_select)
        
        self.setLayout(layout)
        
    def process_folder(self):
        # 1. Open Folder Selection Dialog
        source_folder = QFileDialog.getExistingDirectory(
            self, 
            "Select Root Folder", 
            "", 
            QFileDialog.Option.ShowDirsOnly
        )
        
        if not source_folder:
            self.status_label.setText("Status: Cancelled.")
            return

        # --- UI Updates: Start Scanning State ---
        self.btn_select.setEnabled(False) # Disable button
        self.status_label.setText("Status: Scanning... 0 files found")
        # Set progress bar to 'Busy' mode (scrolling indicator)
        self.progressBar.setRange(0, 0) 
        # Force UI to redraw immediately
        QApplication.processEvents() 

        db_name = "wav_database.db"

        # Delete old DB file to ensure fresh columns
        if os.path.exists(db_name):
            try:
                os.remove(db_name)
            except PermissionError:
                QMessageBox.critical(self, "Error", "Could not overwrite database.\nPlease close any programs using wav_database.db")
                self.reset_ui()
                return

        # 2. Initialize Database
        conn = sqlite3.connect(db_name)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE wav_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT,
                filepath TEXT
            )
        ''')
        
        wav_count = 0
        
        try:
            # 3. Walk through directory tree
            for dirpath, dirnames, filenames in os.walk(source_folder):
                for filename in filenames:
                    if filename.lower().endswith('.wav'):
                        full_path = os.path.join(dirpath, filename)
                        
                        cursor.execute(
                            "INSERT INTO wav_files (filename, filepath) VALUES (?, ?)",
                            (filename, full_path)
                        )
                        wav_count += 1
                        
                        # Update the status label every 50 files to save performance
                        # (Updating UI every single file can be slow on SSDs)
                        if wav_count % 50 == 0:
                            self.status_label.setText(f"Status: Scanning... {wav_count} files found")
                            QApplication.processEvents()

            # 4. Save and Close
            conn.commit()
            conn.close()
            
            msg = f"Success!\n\nDatabase: {db_name}\nTotal WAV files found: {wav_count}"
            self.status_label.setText(f"Status: Completed. Found {wav_count} files.")
            QMessageBox.information(self, "Done", msg)
            
        except Exception as e:
            self.status_label.setText("Status: Error occurred.")
            QMessageBox.critical(self, "Error", f"An error occurred:\n{str(e)}")
        
        finally:
            # --- UI Updates: Reset to Normal State ---
            self.reset_ui()

    def reset_ui(self):
        self.progressBar.setRange(0, 1) # Stop busy mode
        self.progressBar.setValue(1)    # Show full
        self.btn_select.setEnabled(True) # Re-enable button

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = WavDatabaseApp()
    window.show()
    sys.exit(app.exec())