package com.seventhsg.mydj.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

/**
 * Runs while a mix is saved to this phone, so the copy goes on with the app in the background or
 * the screen off. It shows the progress and holds the locks; the page does the copying itself.
 * All state is touched on the main thread only.
 */
public class SaveService extends Service {
    private static final String CHANNEL = "saving", DONE = "saved", CANCEL = "com.seventhsg.mydj.phone.CANCEL_SAVE";
    private static final int ID = 2, DONE_ID = 3;
    /** With the PC gone this long the phone may sleep. The save carries on when the app is opened. */
    private static final long WAIT_MS = 10 * 60 * 1000;

    private static String name = "", stage = "";
    private static int percent;
    private static boolean active, starting, refused;
    private static SaveService live;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable giveUp = () -> pause("Open MyDJ to carry on once your PC is online");
    private PowerManager.WakeLock wake;
    private WifiManager.WifiLock wifi;

    /** How far the save is. The first call starts the service. */
    static void progress(Context c, String n, String s, int p) {
        boolean moved = !s.equals(stage);
        name = n; stage = s; percent = p; active = true;
        if (live != null) { live.show(moved); return; }
        if (starting || refused || s.equals("waiting")) return;
        c.getSystemService(NotificationManager.class).cancel(DONE_ID);
        try {
            starting = true;
            c.startForegroundService(new Intent(c, SaveService.class));
        } catch (RuntimeException notNow) {   // Android allows a start only from an open app
            starting = false;
            refused = true;
        }
    }

    /** The save is over. The text, if any, is for someone who is not looking at the app. */
    static void finish(Context c, String title, String text) {
        active = false;
        stage = "";
        if (live != null) live.stop();
        if (title != null) tell(c, title, text);
    }

    /** The app is on screen: a new start is allowed again. */
    static void appOpened(Context c) {
        refused = false;
        c.getSystemService(NotificationManager.class).cancel(DONE_ID);
    }

    private static void channels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel a = new NotificationChannel(CHANNEL, "Saving a mix", NotificationManager.IMPORTANCE_LOW);
        a.setDescription("Progress while a mix is copied to this phone");
        NotificationChannel b = new NotificationChannel(DONE, "Mix saved", NotificationManager.IMPORTANCE_DEFAULT);
        b.setDescription("When a mix is ready to play, or could not be saved");
        b.setSound(null, null);               // never a ding over the music
        b.enableVibration(true);
        nm.createNotificationChannel(a);
        nm.createNotificationChannel(b);
    }

    private static PendingIntent open(Context c) {
        return PendingIntent.getActivity(c, 7,
            new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP).putExtra(MainActivity.SAVED, true),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private static void tell(Context c, String title, String text) {
        channels(c);
        c.getSystemService(NotificationManager.class).notify(DONE_ID, new Notification.Builder(c, DONE)
            .setSmallIcon(R.drawable.ic_note).setContentTitle(title).setContentText(text)
            .setStyle(new Notification.BigTextStyle().bigText(text))
            .setContentIntent(open(c)).setAutoCancel(true).build());
    }

    @Override
    public void onCreate() {
        super.onCreate();
        live = this;
        starting = false;
        channels(this);
    }

    @Override
    @SuppressWarnings("deprecation")
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification n = notification();
        if (Build.VERSION.SDK_INT >= 29) startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(ID, n);
        if (intent != null && CANCEL.equals(intent.getAction())) MainActivity.save("cancel");
        if (!active) { stop(); return START_NOT_STICKY; }   // over before the service was up
        if (wake == null) {
            wake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mydj:saving");
            wake.setReferenceCounted(false);
            wake.acquire(6 * 60 * 60 * 1000L);
            wifi = ((WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE))
                .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mydj:saving");
            wifi.setReferenceCounted(false);
            wifi.acquire();
        }
        return START_NOT_STICKY;
    }

    private void show(boolean moved) {
        if (moved) {
            handler.removeCallbacks(giveUp);
            if (stage.equals("waiting")) handler.postDelayed(giveUp, WAIT_MS);
        }
        getSystemService(NotificationManager.class).notify(ID, notification());
    }

    private Notification notification() {
        boolean waiting = stage.equals("waiting");
        String what = waiting ? "Waiting for your PC" : stage.equals("mixing") ? "Your PC is mixing it" : "Copying to this phone";
        PendingIntent cancel = PendingIntent.getService(this, 8, new Intent(this, SaveService.class).setAction(CANCEL),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = new Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_note)
            .setContentTitle("Saving " + name)
            .setContentText(waiting ? what : what + ", " + percent + "%")
            .setProgress(100, percent, waiting)
            .setContentIntent(open(this))
            .setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false)
            .setCategory(Notification.CATEGORY_PROGRESS)
            .addAction(new Notification.Action.Builder(null, "Cancel", cancel).build());
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return b.build();
    }

    private void pause(String why) {
        refused = true;
        String n = name;
        stop();
        tell(this, n + " is not saved yet", why);
    }

    /** Android 15 ends background copying after 6 hours a day. */
    @Override
    public void onTimeout(int startId, int type) {
        pause("Open MyDJ to carry on");
    }

    private void stop() {
        handler.removeCallbacks(giveUp);
        if (live == this) live = null;
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacks(giveUp);
        if (live == this) live = null;
        if (wake != null && wake.isHeld()) wake.release();
        if (wifi != null && wifi.isHeld()) wifi.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
