import openvr
import time
import pyautogui
import threading
import math
import sys

# Configuration
SENSITIVITY = 3000.0  # Pixels per meter
CLICK_THRESHOLD = 0.5  # Trigger press threshold (0.0 to 1.0)
DOUBLE_CLICK_TIME = 0.4 # Seconds for double click toggle
POLL_FREQUENCY = 90.0  # Hz

def main():
    print("Initializing OpenVR...")
    try:
        # Use VRApplication_Background to avoid stopping the currently running VR game
        vr_system = openvr.init(openvr.VRApplication_Background)
    except openvr.VRInitError_Init_HmdNotFound:
        print("Error: HMD not found. Please ensure SteamVR is running.")
        return
    except Exception as e:
        print(f"Error initializing OpenVR: {e}")
        return

    print("OpenVR Initialized in Background Mode.")
    print("Turn your RIGHT VR controller SIDEWAYS and use it like a mouse.")
    print("World X/Z movement will be mapped to Mouse X/Y.")
    print("Trigger: Left Click")
    print("Double Trigger: Toggle Mouse Enabled/Disabled")
    print("Grip: Recenter/Reset mouse to center of screen (optional)")
    print("Press Ctrl+C to exit.")

    w, h = pyautogui.size()
    pyautogui.FAILSAFE = False # We handle boundaries manually
    print(f"Screen resolution: {w}x{h}")

    # State
    last_pos = None
    mouse_x, mouse_y = pyautogui.position()
    
    # Simple smoothing
    history_len = 5
    pos_history = []
    
    # Button state
    was_clicked = False
    last_click_time = 0
    is_enabled = False # Start disabled
    reference_height = 0.0
    
    try:
        while True:
            # poll events to keep vr alive
            event = openvr.VREvent_t()
            while vr_system.pollNextEvent(event):
                pass

            # Update poses
            poses = vr_system.getDeviceToAbsoluteTrackingPose(
                openvr.TrackingUniverseStanding, 
                0, 
                openvr.k_unMaxTrackedDeviceCount
            )
            
            # Find the RIGHT active controller
            controller_index = -1
            for i in range(openvr.k_unMaxTrackedDeviceCount):
                if poses[i].bPoseIsValid:
                    device_class = vr_system.getTrackedDeviceClass(i)
                    if device_class == openvr.TrackedDeviceClass_Controller:
                        role = vr_system.getInt32TrackedDeviceProperty(i, openvr.Prop_ControllerRoleHint_Int32)
                        if role == openvr.TrackedControllerRole_RightHand:
                            controller_index = i
                            break
            
            if controller_index == -1:
                # No controller found
                time.sleep(0.1)
                continue

            # Get Controller State (buttons)
            result, state = vr_system.getControllerState(controller_index)
            
            # Get Position (Matrix34)
            # m[0][3] = x, m[1][3] = y, m[2][3] = z
            pose_matrix = poses[controller_index].mDeviceToAbsoluteTracking
            x = pose_matrix[0][3]
            y = pose_matrix[1][3]
            z = pose_matrix[2][3]

            # --- Click & Toggle Logic ---
            trigger_axis = state.rAxis[1].x # Axis 1 is usually trigger
            is_clicked = trigger_axis > CLICK_THRESHOLD
            
            # Detect Rising Edge
            if is_clicked and not was_clicked:
                curr_time = time.time()
                if (curr_time - last_click_time) < DOUBLE_CLICK_TIME:
                    # Double Click Detected -> Toggle
                    is_enabled = not is_enabled
                    print(f"Mouse Control: {'ENABLED' if is_enabled else 'DISABLED'}")
                    if is_enabled:
                         # Sync position to current real mouse when enabling to avoid jump
                         mouse_x, mouse_y = pyautogui.position()
                         reference_height = y # Set reference height (desk level)
                         last_pos = None # Reset delta tracking
                         print(f"Reference Height Set: {reference_height:.2f}")
                else:
                    # Normal Click start
                    last_click_time = curr_time
                    if is_enabled:
                        pyautogui.mouseDown()
            
            # Detect Falling Edge
            if not is_clicked and was_clicked:
                 if is_enabled:
                     pyautogui.mouseUp()
            
            was_clicked = is_clicked

            if not is_enabled:
                time.sleep(0.1)
                continue

            # --- Movement Logic ---
            
            # Position usage

            
            current_pos = (x, z) # Ignore Y (height)
            
            if last_pos is None:
                last_pos = current_pos
            
            # Calculate Delta
            dx = current_pos[0] - last_pos[0]
            dy = current_pos[1] - last_pos[1] # World Z is usually "Depth", so up/down on screen?
            
            # Update last pos
            last_pos = current_pos
            
            # Check for sudden jumps (tracking loss)
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                continue

            # Get Controller Yaw to calibrate "Forward"
            # We want movement relative to the controller's own pointing direction (projected on floor).
            # Even if "sideways", the "Forward" axis (-Z) is likely what the user considers "Up" for the mouse.
            
            # Controller Forward vector is -Z axis of the matrix
            # m[0][2] is R02, m[2][2] is R22
            ctrl_fw_x = -pose_matrix[0][2]
            ctrl_fw_z = -pose_matrix[2][2]
            
            # Angle in X/Z plane
            ctrl_yaw = math.atan2(ctrl_fw_x, ctrl_fw_z)

            # Rotate delta by -ctrl_yaw to align with controller's local space
            
            cos_a = math.cos(-ctrl_yaw)
            sin_a = math.sin(-ctrl_yaw)
            
            rel_dx = dx * cos_a - dy * sin_a
            rel_dy = dx * sin_a + dy * cos_a
            
            # Map:
            # User requested specific mapping:
            # Left (-X) -> Down (+Y)
            # Forward (-Z) -> Left (-X)
            # Right (+X) -> Up (-Y)
            # Back (+Z) -> Right (+X)
            
            # Forward (-Z, negative rel_dy) -> Left (-X, negative move_x)
            # So move_x = rel_dy * SENSITIVITY (since both are negative)
            
            # Left (-X, negative rel_dx) -> Down (+Y, positive move_y)
            # So move_y = -rel_dx * SENSITIVITY (negative * negative = positive)
            
            move_x = rel_dy * SENSITIVITY 
            move_y = -rel_dx * SENSITIVITY 
 
            
            # Move mouse
            # pyautogui.moveRel(move_x, move_y) is easy but can drift.
            # Better to accumulate floats and set absolute.
            
            # Note: 0,0 is top-left.
            # x increases right. y increases down.
            
            # Apply movement ONLY if "touching" (below reference height + threshold)
            # User requested stricter threshold (faster disconnect).
            # 0.01m (1cm) tolerance.
            if y <= reference_height + 0.01:
                mouse_x += move_x
                mouse_y += move_y

                # Clamp to screen safe area to avoid triggering system gestures or sticky corners
                mouse_x = max(1, min(w-2, mouse_x))
                mouse_y = max(1, min(h-2, mouse_y))
                
                # Apply movement
                # Use moveRel for relative or moveTo for absolute
                # To avoid fighting with the real mouse, moveTo is often better if we are the primary
                # specific "absolute" mode logic might be better but let's try direct map.
                try:
                    pyautogui.moveTo(mouse_x, mouse_y, _pause=False)
                except pyautogui.FailSafeException:
                    pass # Ignored since we clamp manually, but just in case
            
            # Loop delay
            time.sleep(1.0 / POLL_FREQUENCY)

    except KeyboardInterrupt:
        print("Stopping...")
        openvr.shutdown()

if __name__ == "__main__":
    main()
