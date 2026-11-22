# visualizer.py
import math
import colorsys
import numpy as np
from scipy import signal
from PIL import Image, ImageDraw, ImageFilter

class Visualizer:
    def __init__(self, width=1280, height=720, fps=30, bg_color=(0,0,0), primary_color=(0,200,255)):
        self.width = width
        self.height = height
        self.fps = fps
        self.mode = "Standard" # Standard, Psychedelic, Cellular
        self.bg_color = bg_color
        self.primary_color = primary_color
        self.prev_frame = None
        
        # Cellular Automata State
        self.grid_scale = 8
        self.ca_w = width // self.grid_scale
        self.ca_h = height // self.grid_scale
        self.ca_grid = np.random.randint(0, 2, (self.ca_h, self.ca_w), dtype=np.uint8)
        self.kernel = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]])

    def _hsv_to_rgb(self, h, s, v):
        r, g, b = colorsys.hsv_to_rgb(h, s, v)
        return (int(r * 255), int(g * 255), int(b * 255))

    def _update_cellular_automata(self, avg_amp, bass_amp):
        # Inject life on beats
        if bass_amp > 0.6:
            noise = np.random.randint(0, 2, (self.ca_h, self.ca_w))
            self.ca_grid = np.clip(self.ca_grid + noise, 0, 1)
        
        # Game of Life Logic
        neighbors = signal.convolve2d(self.ca_grid, self.kernel, mode='same', boundary='wrap')
        birth = (neighbors == 3) & (self.ca_grid == 0)
        survive = ((neighbors == 2) | (neighbors == 3)) & (self.ca_grid == 1)
        self.ca_grid = np.zeros_like(self.ca_grid)
        self.ca_grid[birth | survive] = 1

    def generate_frame(self, audio_chunk, sample_rate, frame_idx):
        time_val = frame_idx / self.fps
        
        # --- Cellular Automata Mode ---
        if self.mode == "Cellular":
            max_val = np.max(np.abs(audio_chunk)) if len(audio_chunk) > 0 else 0
            norm_chunk = audio_chunk / max_val if max_val > 0 else audio_chunk
            avg_amp = np.mean(np.abs(norm_chunk))
            
            # Bass detection
            fft_size = min(2048, len(norm_chunk))
            fft_data = np.abs(np.fft.rfft(norm_chunk[:fft_size]))[:fft_size//2]
            max_fft = np.max(fft_data) if len(fft_data) > 0 else 0
            bass_region = fft_data[:int(len(fft_data)*0.1)]
            bass_amp = (np.mean(bass_region) / max_fft) if max_fft > 0 else 0

            self._update_cellular_automata(avg_amp, bass_amp)

            # Render CA Grid
            ca_img = Image.fromarray(self.ca_grid * 255).convert('L')
            ca_img = ca_img.resize((self.width, self.height), Image.Resampling.NEAREST)
            
            img = Image.new('RGB', (self.width, self.height), 'black')
            
            # Colorize based on time and amplitude
            main_hue = (time_val * 0.1 + avg_amp * 0.5) % 1.0
            main_color = self._hsv_to_rgb(main_hue, 0.8, 1.0)
            
            color_img = Image.new('RGB', (self.width, self.height), main_color)
            img.paste(color_img, (0,0), ca_img)
            
            return img

        # --- Standard / Psychedelic Mode ---
        else:
            if self.mode == "Psychedelic":
                if self.prev_frame is not None:
                    black_screen = Image.new('RGB', (self.width, self.height), 'black')
                    img = Image.blend(black_screen, self.prev_frame, 0.3)
                    draw = ImageDraw.Draw(img)
                else:
                    img = Image.new('RGB', (self.width, self.height), 'black')
                    draw = ImageDraw.Draw(img)
            else:
                img = Image.new('RGB', (self.width, self.height), self.bg_color)
                draw = ImageDraw.Draw(img)

            if len(audio_chunk) == 0:
                self.prev_frame = img
                return img
                
            max_val = np.max(np.abs(audio_chunk))
            if max_val > 0: norm_chunk = audio_chunk / max_val
            else: norm_chunk = audio_chunk

            avg_amp = np.mean(np.abs(norm_chunk))

            # Psychedelic Blobs
            if self.mode == "Psychedelic":
                blob_layer = Image.new('RGB', (self.width, self.height), 'black')
                blob_draw = ImageDraw.Draw(blob_layer)
                for i in range(8):
                    angle = (time_val * 0.5 + i * math.pi / 4)
                    dist = self.width * 0.3 * (1 + math.sin(time_val * 0.8 + i))
                    x = int(self.width/2 + math.cos(angle) * dist)
                    y = int(self.height/2 + math.sin(angle) * dist)
                    r = int(80 + 150 * avg_amp + 50 * math.sin(time_val + i))
                    color = self._hsv_to_rgb(i/8, time_val)
                    blob_draw.ellipse([x-r, y-r, x+r, y+r], fill=color, outline=None)
                blob_layer = blob_layer.filter(ImageFilter.GaussianBlur(radius=15))
                img.paste(blob_layer, (0,0), blob_layer)
                draw = ImageDraw.Draw(img)

            # Frequency Bars
            fft_size = min(2048, len(norm_chunk))
            if fft_size > 0:
                fft_data = np.abs(np.fft.rfft(norm_chunk[:fft_size]))[:fft_size//2]
                max_fft = np.max(fft_data)
                if max_fft > 0: fft_data = fft_data / max_fft
                num_bars = 64
                bar_width = self.width / num_bars
                for i in range(num_bars):
                    idx = int((i / num_bars) * len(fft_data) * 0.8)
                    bar_val = fft_data[idx] if idx < len(fft_data) else 0
                    bar_height = int(bar_val * (self.height * 0.5))
                    x1 = int(i * bar_width + 2)
                    x2 = int((i + 1) * bar_width - 2)
                    y1 = self.height - 20
                    y2 = y1 - bar_height
                    color = self.primary_color
                    if self.mode == "Psychedelic":
                        hue_shift = (i / num_bars + time_val * 0.5) % 1.0
                        color = self._hsv_to_rgb(hue_shift, 0.9, 1.0)
                    draw.rectangle([x1, y2, x2, y1], fill=color)

            self.prev_frame = img
            return img