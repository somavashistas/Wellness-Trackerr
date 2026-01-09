import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
import numpy as np
import time
from .base_camera import VideoCamera

class ExamCamera(VideoCamera):
    def __init__(self):
        super().__init__()
        print("📝 ExamCamera initialized!")
        
        # Initialize MediaPipe Face Landmarker
        base_options = python.BaseOptions(
            model_asset_path='face_landmarker.task'
        )
        options = vision.FaceLandmarkerOptions(
            base_options=base_options,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
            num_faces=5,
            min_face_detection_confidence=0.5,
            min_face_presence_confidence=0.5,
            min_tracking_confidence=0.5
        )
        
        try:
            self.detector = vision.FaceLandmarker.create_from_options(options)
            print("✅ Face Landmarker loaded successfully")
        except Exception as e:
            print(f"\n⚠️  Error: face_landmarker.task model file not found!")
            print("\nPlease download the model file:")
            print("1. Visit: https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task")
            print("2. Download and save it in the project root folder")
            print("3. Make sure it's named: face_landmarker.task")
            raise e
        
        # Alert tracking
        self.eyes_away_frames = 0
        self.multiple_person_frames = 0
        
        # Thresholds (frames before alert)
        self.EYES_AWAY_THRESHOLD = 20
        self.MULTIPLE_PERSON_THRESHOLD = 15
        
        # Eye landmarks - iris center points
        self.LEFT_IRIS = [474, 475, 476, 477]
        self.RIGHT_IRIS = [469, 470, 471, 472]
        
        # Eye corner landmarks for reference
        self.LEFT_EYE_CORNERS = [33, 133]  # left inner, left outer
        self.RIGHT_EYE_CORNERS = [362, 263]  # right inner, right outer
        
        # Session tracking
        self.session_start_time = None
        self.total_eyes_away_time = 0
        self.total_multiple_person_time = 0
        self.eyes_away_start = None
        self.multiple_person_start = None
        self.alert_count = 0

    def release(self):
        """Cleanup MediaPipe and camera"""
        try:
            if hasattr(self, 'detector') and self.detector:
                self.detector.close()
            print("🧹 ExamCamera MediaPipe cleaned up")
        except Exception as e:
            print(f"Warning during MediaPipe cleanup: {e}")
        
        # Call parent release
        super().release()

    def check_eye_direction(self, landmarks, frame_width, frame_height):
        """
        Check if eyes are looking at screen (center) or away
        Returns True if looking at screen, False if looking away
        """
        try:
            # Get left eye iris center
            left_iris_x = np.mean([landmarks[i].x for i in self.LEFT_IRIS]) * frame_width
            left_eye_left = landmarks[self.LEFT_EYE_CORNERS[0]].x * frame_width
            left_eye_right = landmarks[self.LEFT_EYE_CORNERS[1]].x * frame_width
            left_eye_width = abs(left_eye_right - left_eye_left)
            
            # Get right eye iris center
            right_iris_x = np.mean([landmarks[i].x for i in self.RIGHT_IRIS]) * frame_width
            right_eye_left = landmarks[self.RIGHT_EYE_CORNERS[0]].x * frame_width
            right_eye_right = landmarks[self.RIGHT_EYE_CORNERS[1]].x * frame_width
            right_eye_width = abs(right_eye_right - right_eye_left)
            
            # Calculate iris position relative to eye (0 = far left, 0.5 = center, 1 = far right)
            if left_eye_width > 0:
                left_ratio = (left_iris_x - left_eye_left) / left_eye_width
            else:
                left_ratio = 0.5
                
            if right_eye_width > 0:
                right_ratio = (right_iris_x - right_eye_left) / right_eye_width
            else:
                right_ratio = 0.5
            
            # Average both eyes
            avg_ratio = (left_ratio + right_ratio) / 2
            
            # Check if looking at center (screen)
            # Center range is between 0.30 and 0.70
            looking_at_screen = 0.30 < avg_ratio < 0.70
            
            return looking_at_screen, avg_ratio
        except Exception as e:
            print(f"⚠️ Eye direction check error: {e}")
            return True, 0.5

    def draw_alert_box(self, frame, alert_text, position, color):
        """Draw alert box on frame"""
        x, y = position
        font = cv2.FONT_HERSHEY_SIMPLEX
        text_size = cv2.getTextSize(alert_text, font, 0.8, 2)[0]
        
        # Background rectangle
        cv2.rectangle(frame, 
                     (x - 10, y - text_size[1] - 15),
                     (x + text_size[0] + 10, y + 10),
                     color, -1)
        
        # Border
        cv2.rectangle(frame,
                     (x - 10, y - text_size[1] - 15),
                     (x + text_size[0] + 10, y + 10),
                     (255, 255, 255), 3)
        
        # Text
        cv2.putText(frame, alert_text, (x, y),
                   font, 0.8, (255, 255, 255), 2)

    def get_frame(self):
        """Process each frame for exam proctoring"""
        frame = self.get_raw_frame()
        if frame is None:
            return None

        frame = cv2.flip(frame, 1)
        h, w = frame.shape[:2]
        
        try:
            # Convert frame to MediaPipe Image
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            
            # Detect faces
            detection_result = self.detector.detect(mp_image)
            
            num_faces = len(detection_result.face_landmarks) if detection_result.face_landmarks else 0
            looking_at_screen = True
            eye_ratio = 0.5
            
            if detection_result.face_landmarks:
                # Check for multiple people
                if num_faces > 1:
                    self.multiple_person_frames += 1
                    if self.multiple_person_start is None:
                        self.multiple_person_start = time.time()
                else:
                    if self.multiple_person_start is not None:
                        self.total_multiple_person_time += time.time() - self.multiple_person_start
                        self.multiple_person_start = None
                    self.multiple_person_frames = max(0, self.multiple_person_frames - 1)
                
                # Process first face for eye tracking
                landmarks = detection_result.face_landmarks[0]
                
                # Check eye direction
                looking_at_screen, eye_ratio = self.check_eye_direction(landmarks, w, h)
                
                if not looking_at_screen:
                    self.eyes_away_frames += 1
                    if self.eyes_away_start is None:
                        self.eyes_away_start = time.time()
                else:
                    if self.eyes_away_start is not None:
                        self.total_eyes_away_time += time.time() - self.eyes_away_start
                        self.eyes_away_start = None
                    self.eyes_away_frames = max(0, self.eyes_away_frames - 2)
                
                # Draw iris points for visualization
                for idx in self.LEFT_IRIS + self.RIGHT_IRIS:
                    x = int(landmarks[idx].x * w)
                    y = int(landmarks[idx].y * h)
                    cv2.circle(frame, (x, y), 3, (0, 0, 255), -1)
                
                # Draw eye corners
                for idx in self.LEFT_EYE_CORNERS + self.RIGHT_EYE_CORNERS:
                    x = int(landmarks[idx].x * w)
                    y = int(landmarks[idx].y * h)
                    cv2.circle(frame, (x, y), 2, (0, 255, 0), -1)
            else:
                # No face detected - treat as eyes away
                self.eyes_away_frames += 1
                if self.eyes_away_start is None:
                    self.eyes_away_start = time.time()
            
            # Display alerts
            alert_y = 50
            
            # Multiple people alert
            if self.multiple_person_frames > self.MULTIPLE_PERSON_THRESHOLD:
                self.draw_alert_box(frame, "ALERT: Multiple People Detected!", 
                                  (50, alert_y), (0, 0, 255))
                alert_y += 70
                self.alert_count += 1
            
            # Eyes not on screen alert
            if self.eyes_away_frames > self.EYES_AWAY_THRESHOLD:
                self.draw_alert_box(frame, "WARNING: Eyes Not On Screen!", 
                                  (50, alert_y), (0, 140, 255))
                self.alert_count += 1
            
            # Status panel
            status_y = h - 150
            cv2.rectangle(frame, (10, status_y), (450, h - 10), (40, 40, 40), -1)
            cv2.rectangle(frame, (10, status_y), (450, h - 10), (255, 255, 255), 2)
            
            # Status text
            cv2.putText(frame, "EXAM PROCTORING SYSTEM", (20, status_y + 25),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            
            cv2.putText(frame, f"Faces Detected: {num_faces}", (20, status_y + 55),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            
            status_color = (0, 255, 0) if looking_at_screen else (0, 0, 255)
            status_text = "Looking at Screen" if looking_at_screen else "Looking Away"
            cv2.putText(frame, f"Eye Status: {status_text}", (20, status_y + 80),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, status_color, 2)
            
            cv2.putText(frame, f"Eye Position: {eye_ratio:.2f} (Center: 0.30-0.70)", 
                       (20, status_y + 105),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
            
            cv2.putText(frame, f"Alert Counter: {self.eyes_away_frames}/{self.EYES_AWAY_THRESHOLD}", 
                       (20, status_y + 130),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            
            # Add mode indicator
            cv2.putText(frame, "EXAM MODE", (30, h - 20), 
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
            
        except Exception as e:
            print(f"⚠️ Frame processing error: {e}")
            cv2.putText(frame, "Processing Error", (30, 50),
                       cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)

        ret, jpeg = cv2.imencode(".jpg", frame)
        if not ret:
            return None
        return jpeg.tobytes()