import tkinter as tk
from tkinterdnd2 import DND_FILES, TkinterDnD
import subprocess
from tkinter import ttk
import threading
import time
import pyperclip
import sounddevice as sd
import numpy as np
import wave
import tempfile
import os
import whisper

# Sätt FFmpeg-sökväg (cross-platform)
import platform
script_dir = os.path.dirname(os.path.abspath(__file__))
if platform.system() == "Windows":
    ffmpeg_path = os.path.join(script_dir, "ffmpeg.exe")
    if os.path.exists(ffmpeg_path):
        os.environ["PATH"] = script_dir + os.pathsep + os.environ.get("PATH", "")
# På Linux/Mac förväntas ffmpeg vara installerat via pakethanteraren

class Diktafon:
    def __init__(self):
        self.root = TkinterDnD.Tk()
        self.root.title("Diktafon")

        # Glassmorfism: frostat glas-effekt
        self.root.configure(bg='#e8f4f8')  # Ljusblå frostad färg
        self.root.geometry("240x28")  # Kompaktare storlek
        self.root.resizable(False, False)
        self.root.attributes('-topmost', True)  # Alltid överst
        self.root.attributes('-alpha', 0.75)  # Semi-genomskinlig för glaseffekt

        # Ta bort fönsterkanter för rundad effekt
        self.root.overrideredirect(True)

        # Drag-funktionalitet för att flytta fönster
        self.drag_data = {"x": 0, "y": 0}
        self.root.bind('<Button-1>', self.start_drag)
        self.root.bind('<B1-Motion>', self.on_drag)

        # Bind hover events för transparens på hela fönstret
        self.root.bind('<Enter>', self.on_hover_enter)
        self.root.bind('<Leave>', self.on_hover_leave)
        
        # Drag & Drop support
        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind('<<Drop>>', self.on_drop)

        # Silence Removal Toggle
        self.remove_silence_enabled = False
        
        # Global hotkey - högerpil+shift istället för högerpil+enter
        self.setup_global_hotkey()
        
        # Status variabler
        self.is_recording = False
        self.is_paused = False
        self.recorded_audio = []
        self.transcribed_text = ""
        
        # Tidsräkning
        self.recording_start_time = None
        self.total_recording_time = 0
        self.timer_thread = None
        
        # Global hotkey variabler
        self.hotkey_listener = None
        self.hotkey_pressed = {'shift_r': False, 'right': False}
        self.hotkey_callback = None
        self.hotkey_recording = False
        
        # Ljudinspelning variabler (sounddevice)
        self.audio_frames = []
        self.audio_segments = []  # Sparar separata segment vid paus
        self.audio_file_path = None
        self.stream = None
        
        # Ljudinställningar - Whisper-vänligt format
        self.channels = 1  # Mono
        self.rate = 16000  # 16kHz för Whisper
        self.dtype = np.int16
        
        # Ladda Whisper-modell (görs en gång)
        self.whisper_model = None
        
        self.setup_gui()
        
        # Bind hover events efter GUI är skapad
        self.root.after(100, self.bind_hover_events)
        
        # Ladda Whisper efter GUI är skapad
        self.load_whisper_model()
        
    def setup_gui(self):
        # Glassmorfism huvudframe - kompakt
        main_frame = tk.Frame(self.root, bg='#e8f4f8', relief='flat', bd=0)
        main_frame.pack(fill='both', expand=True)

        # Progress state för status-området
        self.progress_active = False
        self.progress_thread = None

        # Allt på en rad - status, knappar, timer, stäng
        row_frame = tk.Frame(main_frame, bg='#e8f4f8')
        row_frame.pack(fill='both', expand=True)

        # Status label - kompakt
        self.status_label = tk.Label(
            row_frame,
            text="Redo",
            bg='#d4e9f2',
            fg='#2c5f7a',
            relief='flat',
            bd=0,
            font=('Segoe UI', 7),
            anchor='w',
            width=8,
            padx=2
        )
        self.status_label.pack(side='left', padx=(0, 2))

        # Moderna knappar - jämna storlekar
        self.rec_button = tk.Button(
            row_frame,
            text="▶",
            command=self.toggle_recording,
            bg='#ff6b6b',
            activebackground='#ff5252',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9, 'bold'),
            fg='white',
            width=1,
            cursor='hand2',
            padx=4,
            pady=0
        )
        self.rec_button.pack(side='left', padx=1)

        self.stop_button = tk.Button(
            row_frame,
            text="■",
            command=self.stop_and_transcribe,
            bg='#95c9db',
            activebackground='#7fb8cc',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9, 'bold'),
            fg='#2c5f7a',
            width=1,
            state='disabled',
            cursor='hand2',
            padx=4,
            pady=0
        )
        self.stop_button.pack(side='left', padx=1)

        self.clear_button = tk.Button(
            row_frame,
            text="🗑",
            command=self.clear_recording,
            bg='#ffd6a5',
            activebackground='#ffc176',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9, 'bold'),
            fg='#4a4a4a',
            width=1,
            cursor='hand2',
            padx=4,
            pady=0
        )
        self.clear_button.pack(side='left', padx=1)

        # AI stjärn-knapp - samma storlek
        self.ai_button = tk.Button(
            row_frame,
            text="★",
            command=self.copy_with_ai_prompt,
            bg='#c8dce6',
            activebackground='#b3cdd9',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9, 'bold'),
            fg='#6b8fa3',
            width=1,
            state='disabled',
            cursor='hand2',
            padx=4,
            pady=0
        )
        self.ai_button.pack(side='left', padx=1)

        # Tystnad Toggle
        self.silence_button = tk.Button(
            row_frame,
            text="🔇",
            command=self.toggle_silence,
            bg='#e8f4f8',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9),
            fg='#aaaaaa',
            width=1,
            cursor='hand2',
            padx=4,
            pady=0
        )
        self.silence_button.pack(side='left', padx=1)

        # Timer label - kompakt
        self.timer_label = tk.Label(
            row_frame,
            text="00:00",
            bg='#d4e9f2',
            fg='#2c5f7a',
            relief='flat',
            bd=0,
            font=('Segoe UI', 7, 'bold'),
            width=5,
            padx=2
        )
        self.timer_label.pack(side='left', padx=2)

        # Stängknapp längst till höger
        close_button = tk.Button(
            row_frame,
            text="✕",
            command=self.root.destroy,
            bg='#ffb3ba',
            activebackground='#ff8a8a',
            relief='flat',
            bd=0,
            font=('Segoe UI', 9, 'bold'),
            fg='#8b0000',
            width=1,
            cursor='hand2',
            padx=4,
            pady=0
        )
        close_button.pack(side='right', padx=(2, 0))
        
        
    def toggle_recording(self):
        if not self.is_recording:
            self.start_recording()
        elif not self.is_paused:
            self.pause_recording()
        else:
            self.resume_recording()
            
    def start_recording(self):
        self.is_recording = True
        self.is_paused = False
        self.audio_frames = []  # Rensa tidigare inspelning
        self.audio_segments = []  # Rensa tidigare segment
        
        # Starta timer - nollställ bara vid NY inspelning
        self.recording_start_time = time.time()
        self.total_recording_time = 0
        self.timer_label.config(text="00:00")  # Nollställ timer vid NY inspelning
        self.start_timer()
        
        self.status_label.config(text="● SPELAR IN", fg='red')
        self.rec_button.config(text="⏸", relief='sunken')
        self.stop_button.config(state='normal')
        
        # Starta ljudinspelning (sounddevice)
        try:
            def audio_callback(indata, frames, time_info, status):
                if self.is_recording and not self.is_paused:
                    self.audio_frames.append(indata.copy())
            
            # Hitta första input-device
            input_device = sd.default.device[0]
            if input_device is None or input_device < 0:
                # Sök efter första device med input
                for i, dev in enumerate(sd.query_devices()):
                    if dev['max_input_channels'] > 0:
                        input_device = i
                        break
            
            self.stream = sd.InputStream(
                device=input_device,
                samplerate=self.rate,
                channels=self.channels,
                dtype=self.dtype,
                callback=audio_callback
            )
            self.stream.start()
            
            print("Startar inspelning...")
            
        except Exception as e:
            print(f"Kunde inte starta inspelning: {e}")
            self.status_label.config(text="Mikrofonfel", fg='red')
        
            
    def pause_recording(self):
        self.is_paused = True
        
        # Uppdatera total tid
        if self.recording_start_time:
            self.total_recording_time += time.time() - self.recording_start_time
        
        self.status_label.config(text="⏸ PAUSAD", fg='orange')
        self.rec_button.config(text="▶", relief='raised')
        
        # Pausa ljudinspelning (sounddevice hanteras via is_paused flaggan)
        # Spara nuvarande segment vid paus
        if self.audio_frames:
            self.audio_segments.append(self.audio_frames.copy())
            self.audio_frames = []
        
        print("Pausar inspelning...")
        
    def resume_recording(self):
        self.is_paused = False
        
        # Starta om timer från nuvarande tidpunkt
        self.recording_start_time = time.time()
        
        self.status_label.config(text="● SPELAR IN", fg='red')
        self.rec_button.config(text="⏸", relief='sunken')
        
        # Återuppta ljudinspelning (sounddevice hanteras via is_paused flaggan)
        # Ingen explicit start behövs - callback samlar data när is_paused=False
        
        print("Återupptar inspelning...")
        
    def stop_and_transcribe(self):
        self.is_recording = False
        self.is_paused = False
        
        # Stoppa timer och beräkna total tid, nollställ timer
        if self.recording_start_time:
            self.total_recording_time += time.time() - self.recording_start_time
            self.recording_start_time = None
        
        # BEHÅLL timer vid stopp - nollställs bara vid ny inspelning eller app-stängning
        
        self.status_label.config(text="⏳ SPARAR...", fg='blue')
        
        # Stoppa ljudinspelning (sounddevice)
        try:
            if self.stream:
                self.stream.stop()
                self.stream.close()
                self.stream = None
        except Exception as e:
            print(f"Stoppfel: {e}")
            self.stream = None
        
        # Återställ knappar
        self.rec_button.config(text="▶", relief='raised')
        self.stop_button.config(state='disabled')
        
        # Spara inspelning och transkribera
        print("Stoppar och transkriberar...")
        threading.Thread(target=self.save_and_transcribe, daemon=True).start()
        
    def load_whisper_model(self):
        """Ladda Whisper-modell i bakgrund"""
        def load_model():
            try:
                self.start_status_progress("Laddar", 5)  # 5 sekunder uppskattad tid
                self.whisper_model = whisper.load_model("small")
                print("Whisper-modell laddad")
                self.stop_status_progress("Redo")
            except Exception as e:
                print(f"Kunde inte ladda Whisper: {e}")
                self.stop_status_progress("Laddningsfel", 'red')
        
        # Ladda modell i bakgrund så GUI inte fryser
        threading.Thread(target=load_model, daemon=True).start()
    
    def transcribe_with_whisper(self):
        """Transkribera ljudfil med Whisper"""
        self.status_label.config(text="⏳ TRANSKRIBERAR...", fg='blue')
        
        # Starta status-progressbar med kalibrerad tid (16s tal = 28s transkription)
        estimated_time = max(5, int(self.total_recording_time * 1.75))  # 1.75x baserat på din data
        self.start_status_progress("Transkriberar", estimated_time)
        
        try:
            if self.whisper_model is None:
                self.stop_status_progress("Modell ej laddad", 'red')
                return
            
            # Transkribera med Whisper - förbättrade inställningar
            result = self.whisper_model.transcribe(
                self.audio_file_path,
                language="sv",  # Svenska
                verbose=False,
                temperature=0,  # Mer deterministisk
                best_of=1,      # Fler försök för bättre kvalitet
                beam_size=1,    # Bättre sökning
                word_timestamps=False,
                condition_on_previous_text=False  # Undvik driftning
            )
            
            # Hämta text från resultat
            self.transcribed_text = result["text"].strip()
            
            if self.transcribed_text:
                # Spara transkription till textfil
                self.save_transcription()
                
                # Kopiera transkription direkt (utan AI-prompt)
                try:
                    pyperclip.copy(self.transcribed_text)
                    print("Transkription kopierad till urklipp")
                except Exception as e:
                    print(f"Kunde inte kopiera: {e}")
                
                self.stop_status_progress("✓ KLART", '#27ae60')
                # Aktivera och gör stjärnan grön - glassmorfism stil
                self.ai_button.config(state='normal', bg='#a8e6cf', fg='#1e7e4f', activebackground='#8dd3b0')
                print(f"Transkription: {self.transcribed_text}")
            else:
                self.stop_status_progress("Inget tal", 'orange')
            
        except Exception as e:
            print(f"Transkriptionsfel: {e}")
            print(f"Feltyp: {type(e)}")
            import traceback
            print("Fullständig traceback:")
            traceback.print_exc()
            
            # Specifik hantering för Whisper tensor-fel
            if "cannot reshape tensor" in str(e):
                self.stop_status_progress("För kort inspelning för Whisper", 'orange')
            elif "No such file or directory" in str(e):
                self.stop_status_progress("Ljudfil saknas", 'red')
            elif "ffmpeg" in str(e).lower():
                self.stop_status_progress("FFmpeg saknas", 'red')
            else:
                self.stop_status_progress("Transkriptionsfel", 'red')
        
        # Blink-effekt när färdig
        self.blink_completion()
        
        # Återställ status efter 3 sekunder
        def reset_status():
            time.sleep(3)
            self.status_label.config(text="Redo", fg='black')
        
        threading.Thread(target=reset_status, daemon=True).start()
    
    def save_transcription(self):
        """Spara transkription till textfil"""
        try:
            script_dir = os.path.dirname(os.path.abspath(__file__))
            transcription_dir = os.path.join(script_dir, "transcriptions")
            os.makedirs(transcription_dir, exist_ok=True)
            
            # Timestamp för filnamn
            import datetime
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            text_file_path = os.path.join(transcription_dir, f"transcription_{timestamp}.txt")
            
            with open(text_file_path, 'w', encoding='utf-8') as f:
                f.write(self.transcribed_text)
            
            print(f"Transkription sparad: {text_file_path}")
            
        except Exception as e:
            print(f"Kunde inte spara transkription: {e}")
        
    def record_audio(self):
        """Inte längre använd - sounddevice callback hanterar inspelning"""
        pass
    
    def start_new_stream(self):
        """Skapa ny stream om den gamla är trasig (sounddevice)"""
        try:
            if self.stream:
                try:
                    self.stream.close()
                except:
                    pass
                self.stream = None
            
            time.sleep(0.1)
            
            def audio_callback(indata, frames, time_info, status):
                if self.is_recording and not self.is_paused:
                    self.audio_frames.append(indata.copy())
            
            # Hitta första input-device
            input_device = sd.default.device[0]
            if input_device is None or input_device < 0:
                # Sök efter första device med input
                for i, dev in enumerate(sd.query_devices()):
                    if dev['max_input_channels'] > 0:
                        input_device = i
                        break
            
            self.stream = sd.InputStream(
                device=input_device,
                samplerate=self.rate,
                channels=self.channels,
                dtype=self.dtype,
                callback=audio_callback
            )
            self.stream.start()
            print("Ny stream skapad")
        except Exception as e:
            print(f"Kunde inte skapa ny stream: {e}")
            self.status_label.config(text="Mikrofonfel", fg='red')
    
    def save_and_transcribe(self):
        """Spara ljudfil och starta transkription"""
        self.status_label.config(text="⏳ TRANSKRIBERAR...", fg='blue')
        
        # Lägg till sista segmentet om det finns frames kvar
        if self.audio_frames:
            self.audio_segments.append(self.audio_frames.copy())
            self.audio_frames = []
        
        if not self.audio_segments:
            self.stop_status_progress("Ingen audio", 'red')
            return

        # Starta status-progressbar
        # Beräkna total tid för alla segment
        total_time = self.total_recording_time
        estimated_time = max(5, int(total_time * 1.75))
        self.start_status_progress("Transkriberar", estimated_time)
        
        script_dir = os.path.dirname(os.path.abspath(__file__))
        audio_dir = os.path.join(script_dir, "recordings")
        os.makedirs(audio_dir, exist_ok=True)
        
        import datetime
        import scipy.io.wavfile as wavfile
        
        all_transcriptions = []
        
        # Transkribera varje segment separat
        for i, segment in enumerate(self.audio_segments):
            if not segment:
                continue
            
            # Kombinera numpy arrays till en
            segment_audio = np.concatenate(segment, axis=0)
            
            if len(segment_audio) < 1600:  # Minst 0.1 sekund
                continue
            
            # Spara segment till temporär fil
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            segment_path = os.path.join(audio_dir, f"segment_{timestamp}_{i}.wav")
            
            try:
                wavfile.write(segment_path, self.rate, segment_audio)
                
                # Transkribera segmentet
                if self.whisper_model:
                    result = self.whisper_model.transcribe(
                        segment_path,
                        language="sv",
                        verbose=False,
                        temperature=0,
                        best_of=1,
                        beam_size=1,
                        word_timestamps=False,
                        condition_on_previous_text=False
                    )
                    text = result["text"].strip()
                    if text:
                        all_transcriptions.append(text)
                
                # Ta bort temporär fil
                if os.path.exists(segment_path):
                    os.remove(segment_path)
                
            except Exception as e:
                print(f"Segment {i} fel: {e}")
        
        # Sätt ihop alla transkriberingar med dubbla radbyten
        # Vi använder \n\n för två radbrytningar mellan varje segment
        self.transcribed_text = "\n\n".join(all_transcriptions)
        
        if self.transcribed_text:
            self.save_transcription()
            try:
                pyperclip.copy(self.transcribed_text)
                print("Transkription kopierad till urklipp")
            except Exception as e:
                print(f"Kunde inte kopiera: {e}")
            
            self.stop_status_progress("✓ KLART", '#27ae60')
            self.ai_button.config(state='normal', bg='#a8e6cf', fg='#1e7e4f', activebackground='#8dd3b0')
        else:
            self.stop_status_progress("Inget tal", 'orange')
        
        self.blink_completion()
        
        def reset_status():
            time.sleep(3)
            self.status_label.config(text="Redo", fg='black')
        threading.Thread(target=reset_status, daemon=True).start()


    def clear_recording(self):
        self.is_recording = False
        self.is_paused = False
        self.audio_frames = []
        self.audio_segments = []
        self.transcribed_text = ""
        
        # Stäng stream om öppen (sounddevice)
        try:
            if self.stream:
                self.stream.stop()
                self.stream.close()
                self.stream = None
        except Exception as e:
            print(f"Stängningsfel: {e}")
            self.stream = None
        
        # Ta bort temp-fil
        if self.audio_file_path and os.path.exists(self.audio_file_path):
            try:
                os.remove(self.audio_file_path)
            except:
                pass
        
        # Återställ timer bara vid RENSA
        self.recording_start_time = None
        self.total_recording_time = 0
        self.timer_label.config(text="00:00")
        
        # Stoppa eventuell progress
        self.stop_status_progress("Redo")
        
        # Återställ GUI
        self.status_label.config(text="Redo", fg='#2c5f7a')
        self.rec_button.config(text="▶", relief='flat', bg='#ff6b6b', fg='white')
        self.stop_button.config(state='disabled')
        # Återställ stjärn-knapp till frostad grå
        self.ai_button.config(state='disabled', bg='#c8dce6', fg='#6b8fa3', activebackground='#b3cdd9')
        
        print("Rensar inspelning...")
        
    def copy_with_ai_prompt(self):
        if self.transcribed_text:
            # Läs AI-prompt från fil
            try:
                script_dir = os.path.dirname(os.path.abspath(__file__))
                prompt_file = os.path.join(script_dir, "ai-prompt.txt")
                
                if os.path.exists(prompt_file):
                    with open(prompt_file, 'r', encoding='utf-8') as f:
                        prompt = f.read().strip() + "\n\n"
                else:
                    # Fallback om filen saknas
                    prompt = "Renskriv och organisera texten så det blir tydligt.\n\n"
            except Exception as e:
                print(f"Kunde inte läsa ai-prompt.txt: {e}")
                prompt = "Renskriv och organisera texten så det blir tydligt.\n\n"
            
            full_text = prompt + self.transcribed_text
            
            try:
                pyperclip.copy(full_text)
                self.status_label.config(text="★ KOPIERAT", fg='green')
                
                # Återställ efter 2 sekunder
                def reset_status():
                    time.sleep(2)
                    self.status_label.config(text="Redo", fg='black')
                
                threading.Thread(target=reset_status, daemon=True).start()
                
            except Exception as e:
                print(f"Kunde inte kopiera: {e}")
                self.status_label.config(text="Kopieringsfel", fg='red')
    
    def start_timer(self):
        """Starta tidsräknare för inspelning"""
        if self.timer_thread is None or not self.timer_thread.is_alive():
            self.timer_thread = threading.Thread(target=self.update_timer, daemon=True)
            self.timer_thread.start()
    
    def update_timer(self):
        """Uppdatera timer kontinuerligt"""
        while self.is_recording:
            if not self.is_paused and self.recording_start_time:
                current_session = time.time() - self.recording_start_time
                total_time = self.total_recording_time + current_session
                
                minutes = int(total_time // 60)
                seconds = int(total_time % 60)
                time_str = f"{minutes:02d}:{seconds:02d}"
                
                # Uppdatera GUI säkert
                self.root.after(0, lambda: self.timer_label.config(text=time_str))
                
            time.sleep(1)
    
    def start_status_progress(self, message, estimated_seconds):
        """Starta progressbar i status-fältet"""
        self.progress_active = True
        self.status_label.config(text=f"{message}...", fg='blue')
        
        def animate_progress():
            dots = 0
            start_time = time.time()
            
            while self.progress_active:
                elapsed = time.time() - start_time
                progress_percent = min(95, (elapsed / estimated_seconds) * 100)
                
                # Animera med prickar
                dot_count = (dots % 4)
                dot_str = "." * dot_count
                
                # Visa progress i procent efter meddelandet
                if elapsed > 1:  # Visa procent efter 1 sekund
                    display_text = f"{message} {int(progress_percent)}%{dot_str}"
                else:
                    display_text = f"{message}{dot_str}"
                
                self.root.after(0, lambda: self.status_label.config(text=display_text))
                
                time.sleep(0.5)
                dots += 1
                
                # Auto-stop efter max tid
                if elapsed >= estimated_seconds * 1.5:
                    break
        
        self.progress_thread = threading.Thread(target=animate_progress, daemon=True)
        self.progress_thread.start()
    
    def stop_status_progress(self, final_message, color='black'):
        """Stoppa progressbar och sätt slutmeddelande"""
        self.progress_active = False
        self.status_label.config(text=final_message, fg=color)
    
    def on_hover_enter(self, event):
        """Gör nästan helt synlig vid hover - behåll lätt frostat"""
        self.root.attributes('-alpha', 0.95)

    def on_hover_leave(self, event):
        """Återgå till frostad transparens"""
        self.root.attributes('-alpha', 0.75)
    
    def blink_completion(self):
        """Blink-effekt när transkription är färdig - glassmorfism stil"""
        def blink():
            for _ in range(3):
                self.root.attributes('-alpha', 1.0)
                time.sleep(0.15)
                self.root.attributes('-alpha', 0.75)
                time.sleep(0.15)

        threading.Thread(target=blink, daemon=True).start()
    
    def setup_global_hotkey(self):
        """Konfigurera global hotkey - högerpil+shift"""
        try:
            import pynput
            from pynput import keyboard
            
            def on_hotkey_start():
                try:
                    # Starta/återuppta inspelning när båda tangenterna trycks ned
                    if not self.hotkey_recording:
                        print("Push-to-talk: Startar/återupptar inspelning")
                        self.hotkey_recording = True
                        if not self.is_recording:
                            self.root.after(0, self.start_recording)
                        elif self.is_paused:
                            self.root.after(0, self.resume_recording)
                except Exception as e:
                    print(f"Hotkey start-fel: {e}")
            
            def on_hotkey_stop():
                try:
                    # Pausa inspelning när tangenterna släpps (fortsätt samla)
                    if self.hotkey_recording:
                        print("Push-to-talk: Pausar inspelning")
                        self.hotkey_recording = False
                        if self.is_recording and not self.is_paused:
                            self.root.after(0, self.pause_recording)
                except Exception as e:
                    print(f"Hotkey stop-fel: {e}")
            
            # Starta listener i separat tråd
            def start_listener():
                try:
                    # Högerpil + Shift kombinationshemtning
                    with keyboard.Listener(
                        on_press=self.on_key_press,
                        on_release=self.on_key_release
                    ) as listener:
                        self.hotkey_listener = listener
                        self.hotkey_pressed = {'shift_r': False, 'right': False, 'end': False}
                        self.hotkey_start_callback = on_hotkey_start
                        self.hotkey_stop_callback = on_hotkey_stop
                        listener.join()
                except Exception as e:
                    print(f"Listener-fel: {e}")
            
            threading.Thread(target=start_listener, daemon=True).start()
            print("Global hotkey konfigurerad: Höger Shift + Högerpil (push-to-talk)")
                
        except ImportError:
            print("pynput ej installerat - global hotkey ej tillgänglig")
        except Exception as e:
            print(f"Kunde inte sätta upp global hotkey: {e}")
    
    def on_key_press(self, key):
        """Hantera key press för global hotkey"""
        try:
            from pynput import keyboard
            if key == keyboard.Key.shift_r:  # Specifikt höger shift
                self.hotkey_pressed['shift_r'] = True
            elif key == keyboard.Key.right:
                self.hotkey_pressed['right'] = True

    def toggle_silence(self):
        self.remove_silence_enabled = not self.remove_silence_enabled
        if self.remove_silence_enabled:
            self.silence_button.config(fg='#2c3e50', bg='#d4e9f2', relief='sunken')
            self.status_label.config(text="Tystnad PÅ", fg='#2c3e50')
        else:
            self.silence_button.config(fg='#aaaaaa', bg='#e8f4f8', relief='flat')
            self.status_label.config(text="Tystnad AV", fg='#aaaaaa')
        
        # Återställ status efter 1 sekund
        def reset_status():
            time.sleep(1)
            if not self.is_recording:
                self.status_label.config(text="Redo", fg='#2c5f7a')
        threading.Thread(target=reset_status, daemon=True).start()

    def on_drop(self, event):
        """Hantera släppta filer"""
        if self.is_recording:
            return
            
        files = self.root.tk.splitlist(event.data)
        if files:
            file_path = files[0]
            print(f"Fil släppt: {file_path}")
            threading.Thread(target=self.process_dropped_file, args=(file_path,), daemon=True).start()
    
    def process_dropped_file(self, file_path):
        """Bearbeta släppt fil: Transkribera och ev. ta bort tystnad"""
        self.status_label.config(text="Bearbetar...", fg='blue')
        self.start_status_progress("Bearbetar", 10)
        
        try:
            # Ta bort tystnad om aktiverat
            processed_path = file_path
            if self.remove_silence_enabled:
                self.status_label.config(text="Tystnad...", fg='blue')
                processed_path = self.remove_silence_ffmpeg(file_path)
                if not processed_path:
                    self.stop_status_progress("Kunde ej rensa", 'red')
                    return
            
            # Transkribera
            if self.whisper_model is None:
                self.load_whisper_model_sync()
            
            self.status_label.config(text="Transkriberar...", fg='blue')
            
            result = self.whisper_model.transcribe(
                processed_path,
                language="sv",
                verbose=False
            )
            
            self.transcribed_text = result["text"].strip()
            
            if self.transcribed_text:
                self.save_transcription()
                pyperclip.copy(self.transcribed_text)
                self.stop_status_progress("✓ KLART", '#27ae60')
                self.ai_button.config(state='normal', bg='#a8e6cf', fg='#1e7e4f')
            else:
                self.stop_status_progress("Ingen text", 'orange')
            
            # Städa upp temporär fil
            if processed_path != file_path and os.path.exists(processed_path):
                os.remove(processed_path)
                
        except Exception as e:
            print(f"Fel vid bearbetning: {e}")
            self.stop_status_progress("Fel", 'red')
            
        self.progress_active = False

    def remove_silence_ffmpeg(self, input_path):
        """Använd ffmpeg för att ta bort tystnad"""
        try:
            fd, output_path = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            
            # FFmpeg kommando för silenceremove
            # stop_periods=-1: ta bort all tystnad
            # stop_duration=0.5: tystnad måste vara minst 0.5s
            # stop_threshold=-30dB: tystnad under -30dB
            cmd = [
                "ffmpeg", "-y",
                "-i", input_path,
                "-af", "silenceremove=stop_periods=-1:stop_duration=0.5:stop_threshold=-30dB",
                "-ar", "16000",
                "-ac", "1",
                output_path
            ]
            
            # Kör ffmpeg (använd script_dir om ffmpeg finns där)
            if os.path.exists(os.path.join(script_dir, "ffmpeg.exe")):
                 cmd[0] = os.path.join(script_dir, "ffmpeg.exe")
                 
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return output_path
            
        except subprocess.CalledProcessError as e:
            print(f"FFmpeg fel: {e}")
            return None
        except Exception as e:
            print(f"Fel vid tystnadsrensning: {e}")
            return None

    def load_whisper_model_sync(self):
        """Synkron laddning om den inte är klar"""
        if self.whisper_model is None:
             self.whisper_model = whisper.load_model("small")
            elif key == keyboard.Key.end:
                self.hotkey_pressed['end'] = True
            
            # Kontrollera Höger Shift + Högerpil (Push-to-talk)
            if self.hotkey_pressed['shift_r'] and self.hotkey_pressed['right']:
                self.hotkey_start_callback()
            
            # Kontrollera Shift (höger) + End (Stoppa)
            if self.hotkey_pressed['shift_r'] and self.hotkey_pressed['end']:
                if self.is_recording:
                    print("Hotkey: Stoppar inspelning via Shift+End")
                    self.root.after(0, self.stop_and_transcribe)
                
        except Exception as e:
            pass
    
    def on_key_release(self, key):
        """Hantera key release för global hotkey"""
        try:
            from pynput import keyboard
            if key == keyboard.Key.shift_r:  # Specifikt höger shift
                self.hotkey_pressed['shift_r'] = False
                # Stoppa push-to-talk om shift släpps
                if self.hotkey_recording:
                    self.hotkey_stop_callback()
            elif key == keyboard.Key.right:
                self.hotkey_pressed['right'] = False
                # Stoppa push-to-talk om pilen släpps
                if self.hotkey_recording:
                    self.hotkey_stop_callback()
            elif key == keyboard.Key.end:
                self.hotkey_pressed['end'] = False
        except Exception as e:
            pass
    
    def start_drag(self, event):
        """Starta drag av fönster"""
        self.drag_data["x"] = event.x
        self.drag_data["y"] = event.y

    def on_drag(self, event):
        """Flytta fönster vid drag"""
        deltax = event.x - self.drag_data["x"]
        deltay = event.y - self.drag_data["y"]
        x = self.root.winfo_x() + deltax
        y = self.root.winfo_y() + deltay
        self.root.geometry(f"+{x}+{y}")

    def bind_hover_events(self):
        """Bind hover events till alla widgets för bättre coverage"""
        def bind_to_widget(widget):
            widget.bind('<Enter>', self.on_hover_enter)
            widget.bind('<Leave>', self.on_hover_leave)
            for child in widget.winfo_children():
                bind_to_widget(child)

        bind_to_widget(self.root)
        
    def run(self):
        try:
            self.root.mainloop()
        finally:
            # Städa upp vid stängning
            self.cleanup()
    
    def cleanup(self):
        """Städa upp resurser vid stängning"""
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except:
                pass
        
        # Ta bort temp-fil
        if self.audio_file_path and os.path.exists(self.audio_file_path):
            try:
                os.remove(self.audio_file_path)
            except:
                pass

if __name__ == "__main__":
    app = Diktafon()
    app.run()