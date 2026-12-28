package com.sunflower.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.view.accessibility.AccessibilityEvent

/**
 * Enables bidirectional remote touch/swipe control on Android when explicitly
 * enabled by the user inside Android Accessibility Settings.
 */
class SunflowerAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: SunflowerAccessibilityService? = null
            private set
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // UI tree inspection is performed on demand rather than logging every event.
    }

    override fun onInterrupt() {
        // No-op when Android temporarily interrupts gesture delivery.
    }

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    fun performNormalizedTap(normX: Float, normY: Float): Boolean {
        val metrics = resources.displayMetrics
        val x = normX.coerceIn(0f, 1f) * metrics.widthPixels
        val y = normY.coerceIn(0f, 1f) * metrics.heightPixels
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, 60L))
            .build()
        return dispatchGesture(gesture, null, null)
    }

    fun performNormalizedSwipe(
        startX: Float,
        startY: Float,
        endX: Float,
        endY: Float,
        durationMs: Long,
    ): Boolean {
        val metrics = resources.displayMetrics
        val path = Path().apply {
            moveTo(startX.coerceIn(0f, 1f) * metrics.widthPixels, startY.coerceIn(0f, 1f) * metrics.heightPixels)
            lineTo(endX.coerceIn(0f, 1f) * metrics.widthPixels, endY.coerceIn(0f, 1f) * metrics.heightPixels)
        }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs.coerceIn(50L, 2000L)))
            .build()
        return dispatchGesture(gesture, null, null)
    }
}
