package me.shind0.carrotweb;

import android.service.notification.NotificationListenerService;

/** Android tells which music plays only to an app that may read notifications. This one never looks at a notification: nothing is overridden here. */
public final class MusicAccess extends NotificationListenerService {}
