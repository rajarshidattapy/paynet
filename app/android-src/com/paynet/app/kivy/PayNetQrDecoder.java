// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Flowpay
// ZXing decode helpers for the QR scanner. Doing the pixel work in Java keeps
// multi-megabyte frames out of pyjnius array conversions: Python hands over
// one NV21 byte[] (or an image URI) and gets back the decoded text or null.
package com.paynet.app.kivy;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.LuminanceSource;
import com.google.zxing.MultiFormatReader;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.Result;
import com.google.zxing.common.HybridBinarizer;

import java.io.InputStream;
import java.util.Collections;
import java.util.EnumMap;
import java.util.Map;

public final class PayNetQrDecoder {

    /** Longest edge a gallery image is downsampled to before decoding. */
    private static final int GALLERY_MAX_EDGE_PX = 2048;

    private PayNetQrDecoder() {
    }

    /**
     * Decode one NV21 camera preview frame. Only the Y (luminance) plane is
     * read, so the frame needs no colour conversion or rotation: QR decoding
     * is orientation independent.
     */
    public static String decodeNv21(byte[] data, int width, int height) {
        if (data == null || width <= 0 || height <= 0
                || data.length < width * height) {
            return null;
        }
        LuminanceSource source = new PlanarYUVLuminanceSource(
                data, width, height, 0, 0, width, height, false);
        return decodeWithInvert(source, false);
    }

    /** Decode a picked image (content:// or file:// URI). */
    public static String decodeImageUri(Context context, String uriString)
            throws Exception {
        Uri uri = Uri.parse(uriString);
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        InputStream boundsStream = context.getContentResolver().openInputStream(uri);
        try {
            BitmapFactory.decodeStream(boundsStream, null, bounds);
        } finally {
            if (boundsStream != null) {
                boundsStream.close();
            }
        }
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) {
            throw new IllegalArgumentException("not an image");
        }
        int sample = 1;
        while (Math.max(bounds.outWidth, bounds.outHeight) / sample
                > GALLERY_MAX_EDGE_PX) {
            sample *= 2;
        }
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = sample;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        Bitmap bitmap;
        InputStream stream = context.getContentResolver().openInputStream(uri);
        try {
            bitmap = BitmapFactory.decodeStream(stream, null, options);
        } finally {
            if (stream != null) {
                stream.close();
            }
        }
        if (bitmap == null) {
            throw new IllegalArgumentException("image could not be decoded");
        }
        try {
            int width = bitmap.getWidth();
            int height = bitmap.getHeight();
            int[] pixels = new int[width * height];
            bitmap.getPixels(pixels, 0, width, 0, 0, width, height);
            return decodeWithInvert(
                    new RGBLuminanceSource(width, height, pixels), true);
        } finally {
            bitmap.recycle();
        }
    }

    /** Try the image as captured, then inverted (light-on-dark QR codes). */
    private static String decodeWithInvert(LuminanceSource source,
                                           boolean tryHarder) {
        String text = decodeOnce(source, tryHarder);
        if (text != null) {
            return text;
        }
        return decodeOnce(source.invert(), tryHarder);
    }

    private static String decodeOnce(LuminanceSource source, boolean tryHarder) {
        Map<DecodeHintType, Object> hints = new EnumMap<>(DecodeHintType.class);
        hints.put(DecodeHintType.POSSIBLE_FORMATS,
                Collections.singletonList(BarcodeFormat.QR_CODE));
        hints.put(DecodeHintType.CHARACTER_SET, "UTF-8");
        if (tryHarder) {
            hints.put(DecodeHintType.TRY_HARDER, Boolean.TRUE);
        }
        MultiFormatReader reader = new MultiFormatReader();
        try {
            Result result = reader.decode(
                    new BinaryBitmap(new HybridBinarizer(source)), hints);
            return result.getText();
        } catch (ReaderException notFound) {
            // No QR in this frame: the normal case while the camera is idle.
            return null;
        } catch (RuntimeException malformed) {
            return null;
        }
    }
}
