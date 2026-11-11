import os

# Tells OpenCV to use the Raspberry Pi display system
# so the camera window can open properly
os.environ["QT_QPA_PLATFORM"] = "xcb"

# Import the Raspberry Pi camera library
from picamera2 import Picamera2

# Import YOLO for running the trained cat identification model
from ultralytics import YOLO

# Import OpenCV for displaying the camera image on screen
import cv2


# Load the custom YOLO model that was trained to identify
# Kujza, Okja, and Zeusu
model = YOLO("/home/catslife/cat-litter-mat/models/v3/best_ncnn_model")


# Create the Raspberry Pi camera object
picam2 = Picamera2()

# Set the camera image format and resolution
config = picam2.create_preview_configuration(
    main={"format": "RGB888", "size": (416, 320)}
)

# Apply the camera settings
picam2.configure(config)

# Start the Raspberry Pi camera
picam2.start()


while True:

    # Take one image frame from the camera
    frame = picam2.capture_array()
    
    # Rotate the image 90 degrees
    #frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)

    # Send the camera frame through the trained YOLO model
    # The model looks for Kujza, Okja, or Zeusu
    # conf=0.35 means detections below 35% confidence are ignored
    results = model(
        frame,
        imgsz=320,
        conf=0.35,
        verbose=False
    )

    # Add the bounding box, cat name, and confidence
    # level onto the camera image
    image = results[0].plot()

    # Show the finished camera image in a window
    cv2.imshow("Cat Identification", image)

    # Stop the program when the q key is pressed
    if cv2.waitKey(1) & 0xFF == ord("q"):
        break


# Stop the Raspberry Pi camera
picam2.stop()

# Close the camera display window
cv2.destroyAllWindows()
