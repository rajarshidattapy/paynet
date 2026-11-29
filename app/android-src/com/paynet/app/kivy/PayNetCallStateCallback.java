// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Flowpay
// Call-state callback for TelephonyManager.registerTelephonyCallback (API 31+).
// registerTelephonyCallback takes a TelephonyCallback *subclass* that also
// implements CallStateListener. pyjnius can implement interfaces but cannot
// subclass the abstract TelephonyCallback, and passing a bare interface proxy
// makes ART abort the whole process ("JNI DETECTED ERROR: bad arguments").
// This class is the subclass; it forwards each state to a Python-implemented
// Listener.
package com.paynet.app.kivy;

import android.annotation.TargetApi;
import android.telephony.TelephonyCallback;
import android.util.Log;

@TargetApi(31)
public final class PayNetCallStateCallback extends TelephonyCallback
        implements TelephonyCallback.CallStateListener {

    public interface Listener {
        void onCallStateChanged(int state);
    }

    private final Listener listener;

    public PayNetCallStateCallback(Listener listener) {
        this.listener = listener;
    }

    @Override
    public void onCallStateChanged(int state) {
        try {
            listener.onCallStateChanged(state);
        } catch (Throwable error) {
            // Never let a listener failure take the app down from a binder
            // callback.
            Log.e("PayNet", "Call-state listener failed", error);
        }
    }
}
