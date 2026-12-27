package com.seventhsg.mydj.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.drawable.Icon;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;

/**
 * Runs while the set plays on this phone. It gives Android a media session (lock screen, headset
 * and watch buttons), pauses for calls and for headphones being pulled out, and holds the locks
 * that keep the CPU and Wi-Fi awake with the screen off.
 *
 * It does not ask for audio focus: the sound belongs to the web page, and a second request from
 * here could make Android pause the page. All state is touched on the main thread only.
 */
public class PlaybackService extends Service {
    private static final String CHANNEL = "playing";
    private static final String CONTROL = "com.seventhsg.mydj.phone.CONTROL";

    /** What the page last said is playing. Kept here so it survives until the service starts. */
    static final class Now {
        String title = "MyDJ";
        String subtitle = "Playing from your PC";
        long durationMs = -1;
        long positionMs = 0;
        long at = SystemClock.elapsedRealtime();
        float speed = 1f;
        boolean playing = false;
        boolean canNext = false;
    }

    private static Now now = new Now();
    private static PlaybackService live;

    static void update(Now n) {
        now = n;
        if (live != null) live.show();
    }

    private MediaSession session;
    private PowerManager.WakeLock wake;
    private WifiManager.WifiLock wifi;
    private boolean pausedByCall;
    private AudioManager.OnModeChangedListener onMode;

    private final BroadcastReceiver noisy = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            // Headphones pulled out or Bluetooth gone: never carry on out loud.
            if (now.playing) MainActivity.media("pause");
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        live = this;
        session = new MediaSession(this, "MyDJ");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { user("play"); }
            @Override public void onPause() { user("pause"); }
            @Override public void onStop() { user("pause"); }
            @Override public void onSkipToNext() { user("next"); }
            @Override public void onSkipToPrevious() { user("previous"); }
        });
        session.setSessionActivity(open());
        session.setActive(true);

        IntentFilter f = new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(noisy, f, RECEIVER_NOT_EXPORTED);
        else registerReceiver(noisy, f);

        if (Build.VERSION.SDK_INT >= 31) {
            onMode = mode -> {
                boolean call = mode == AudioManager.MODE_RINGTONE || mode == AudioManager.MODE_IN_CALL
                    || mode == AudioManager.MODE_IN_COMMUNICATION;
                if (call && now.playing && !pausedByCall) {
                    pausedByCall = true;
                    MainActivity.media("pause");
                } else if (mode == AudioManager.MODE_NORMAL && pausedByCall) {
                    pausedByCall = false;
                    MainActivity.media("play");
                }
            };
            getSystemService(AudioManager.class).addOnModeChangedListener(getMainExecutor(), onMode);
        }
    }

    /** A button the user pressed. It overrules the automatic resume after a call. */
    private void user(String action) {
        pausedByCall = false;
        MainActivity.media(action);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm.getNotificationChannel(CHANNEL) == null) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Playing", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("Shown while MyDJ plays on this phone");
            nm.createNotificationChannel(ch);
        }
        publishState();
        Notification n = notification();
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        else startForeground(1, n);

        if (intent != null && CONTROL.equals(intent.getAction())) {
            String a = intent.getStringExtra("do");
            if (a != null) user(a);
        }
        locks();
        return START_NOT_STICKY;
    }

    @SuppressWarnings("deprecation")
    private void locks() {
        if (wake == null) {
            wake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mydj:playing");
            wake.setReferenceCounted(false);
        }
        wake.acquire(6 * 60 * 60 * 1000L); // a long set at most; renewed by every start
        if (wifi == null) {
            // High performance works with the screen off, low latency does not. From Android 14 the
            // system swaps in low latency anyway, so there the page's sound buffer has to cover it.
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            wifi = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mydj:playing");
            wifi.setReferenceCounted(false);
            wifi.acquire();
        }
    }

    private void show() {
        publishState();
        getSystemService(NotificationManager.class).notify(1, notification());
    }

    private void publishState() {
        Now n = now;
        MediaMetadata.Builder m = new MediaMetadata.Builder()
            .putString(MediaMetadata.METADATA_KEY_TITLE, n.title)
            .putString(MediaMetadata.METADATA_KEY_ARTIST, n.subtitle);
        if (n.durationMs > 0) m.putLong(MediaMetadata.METADATA_KEY_DURATION, n.durationMs);
        session.setMetadata(m.build());
        long actions = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE
            | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SKIP_TO_PREVIOUS;
        if (n.canNext) actions |= PlaybackState.ACTION_SKIP_TO_NEXT;
        session.setPlaybackState(new PlaybackState.Builder()
            .setActions(actions)
            .setState(n.playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                n.positionMs, n.playing ? n.speed : 0f, n.at)
            .build());
    }

    private PendingIntent open() {
        return PendingIntent.getActivity(this, 0,
            new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification.Action button(int id, int icon, String label, String action) {
        Intent i = new Intent(this, PlaybackService.class).setAction(CONTROL).putExtra("do", action);
        PendingIntent p = PendingIntent.getService(this, id, i,
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Action.Builder(Icon.createWithResource("android", icon), label, p).build();
    }

    private Notification notification() {
        Now n = now;
        Notification.Builder b = new Notification.Builder(this, CHANNEL)
            .setContentTitle(n.title)
            .setContentText(n.subtitle)
            .setSmallIcon(R.drawable.ic_note)
            .setContentIntent(open())
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setCategory(Notification.CATEGORY_TRANSPORT)
            .addAction(button(1, android.R.drawable.ic_media_previous, "Previous", "previous"))
            .addAction(n.playing
                ? button(2, android.R.drawable.ic_media_pause, "Pause", "pause")
                : button(3, android.R.drawable.ic_media_play, "Play", "play"));
        if (n.canNext) b.addAction(button(4, android.R.drawable.ic_media_next, "Next", "next"));
        Notification.MediaStyle style = new Notification.MediaStyle().setMediaSession(session.getSessionToken());
        if (n.canNext) style.setShowActionsInCompactView(0, 1, 2);
        else style.setShowActionsInCompactView(0, 1);
        return b.setStyle(style).build();
    }

    @Override
    public void onDestroy() {
        if (live == this) live = null;
        unregisterReceiver(noisy);
        if (Build.VERSION.SDK_INT >= 31 && onMode != null) {
            getSystemService(AudioManager.class).removeOnModeChangedListener(onMode);
        }
        session.setActive(false);
        session.release();
        if (wake != null && wake.isHeld()) wake.release();
        if (wifi != null && wifi.isHeld()) wifi.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
