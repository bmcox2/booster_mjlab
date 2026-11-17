# Sourced on the K1 by robot_conversation.sh and robot_probe.sh: finds the USB mic and speaker, and gives the
# speech loop two ALSA devices it can open at its own sample rates.
#
# Why: the speech loop opens the mic at 16 kHz and the speaker at 24 kHz, one channel. A bare USB sound card
# ("hw:...") usually only accepts 44.1 / 48 kHz, and PortAudio (the library Python records and plays through)
# doesn't convert. An ALSA "plug" device does. They are defined in a file of our own and switched on with
# $ALSA_CONFIG_PATH for our processes only: /etc/asound.conf (managed by Booster) and ~/.asoundrc stay untouched.
#
# After `k1_audio_find`: $MIC_CARD / $SPEAKER_CARD hold ALSA card names (empty = not found). Override either by
# setting it before the call, e.g. SPEAKER_CARD=Device.

k1_audio_find() {
  # /proc/asound/cards lines look like:  " 1 [XFMDPV0018     ]: USB-Audio - XFM-DP-V0.0.18"
  if [[ -z "${MIC_CARD:-}" ]]; then
    MIC_CARD=$(sed -n 's/^ *[0-9]\+ \[\([^] ]*\) *\]: USB-Audio.*XFM.*/\1/p' /proc/asound/cards | head -1)
  fi
  if [[ -z "${SPEAKER_CARD:-}" ]]; then
    SPEAKER_CARD=$(grep 'USB-Audio' /proc/asound/cards | grep -v XFM | sed -n 's/^ *[0-9]\+ \[\([^] ]*\) *\]:.*/\1/p' | head -1)
  fi
  export MIC_CARD SPEAKER_CARD
}

k1_audio_conf() {  # k1_audio_conf FILE: write the plug devices, export ALSA_CONFIG_PATH
  local conf=$1
  {
    echo "# written by tools/robot_audio.sh at $(date '+%F %T'); used only through \$ALSA_CONFIG_PATH"
    if [[ -n "${SPEAKER_CARD:-}" ]]; then
      echo "pcm.k1_speaker { type plug  slave.pcm \"hw:CARD=$SPEAKER_CARD,DEV=0\"  hint { show on  description \"k1_speaker\" } }"
    fi
    if [[ -n "${MIC_CARD:-}" ]]; then
      echo "pcm.k1_mic { type plug  slave.pcm \"hw:CARD=$MIC_CARD,DEV=0\"  hint { show on  description \"k1_mic\" } }"
    fi
  } > "$conf"
  export ALSA_CONFIG_PATH=/usr/share/alsa/alsa.conf:$conf
}
