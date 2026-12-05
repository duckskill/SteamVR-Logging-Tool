"""Known VR-related process names -> group. Matching is case-insensitive on the exe name."""

GROUPS = {
    "SteamVR": [
        "vrserver.exe", "vrmonitor.exe", "vrcompositor.exe", "vrdashboard.exe",
        "vrwebhelper.exe", "vrstartup.exe", "steamtours.exe", "steamvr_room_setup.exe",
        "steamvr_tutorial.exe", "vrcmd.exe", "vrpathreg.exe", "vrurlhandler.exe",
        "lighthouse_console.exe", "restarthelper.exe", "removeusbhelper.exe",
    ],
    "VRChat": [
        "vrchat.exe", "start_protected_game.exe", "launch.exe", "easyanticheat_eos.exe",
        "easyanticheat.exe", "yt-dlp.exe", "unitycrashhandler64.exe",
    ],
    "Steam": ["steam.exe", "steamwebhelper.exe", "steamservice.exe", "gameoverlayui.exe"],
    "Headset / streaming": [
        "virtualdesktop.streamer.exe", "virtualdesktop.service.exe", "ovrserver_x64.exe",
        "ovrredir.exe", "ovrservicelauncher.exe", "oculusclient.exe", "oculusdash.exe",
        "alvr dashboard.exe", "alvr launcher.exe", "steamlink.exe", "pico connect.exe",
        "streaming assistant.exe", "mixedrealityportal.exe",
    ],
    "Overlays / tools": [
        "advancedsettings.exe", "ovr toolkit.exe", "xsoverlay.exe", "vrcx.exe",
        "cefsharp.browsersubprocess.exe", "oyasumivr.exe", "overlay-sidecar.exe",
        "vrcfacetracking.exe", "vrcosc.exe", "slimevr.exe", "fpsvr.exe", "standable.exe",
        "ovr-smoothtracking.exe", "desktop+.exe", "desktopplus.exe", "naturallocomotion.exe",
        "openvr-spacecalibrator.exe", "spacecalibrator.exe", "vrcvideocacher.exe",
        "discord.exe", "obs64.exe",
    ],
}

# Helpers that normally run as many instances / respawn constantly; don't log start/exit for these.
NOISY = {"vrwebhelper.exe", "steamwebhelper.exe", "cefsharp.browsersubprocess.exe",
         "yt-dlp.exe", "discord.exe", "vrcmd.exe", "vrpathreg.exe", "vrurlhandler.exe"}

_BY_NAME = {name: group for group, names in GROUPS.items() for name in names}


def group_of(name):
    """Return the catalog group for an exe name, or None if it isn't a known VR process."""
    return _BY_NAME.get(name.lower())
