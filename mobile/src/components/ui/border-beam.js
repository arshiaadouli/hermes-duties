// An animated border: a band of colour runs round the edge of whatever it wraps. Redrawn for
// React Native from BeamBorder (Hyperiux Vault, on 21st.dev), the "md" size and "colorful"
// palette. The web original writes CSS for each card (conic gradients, masks, @property),
// which a phone cannot draw. Here a square with a gradient on its top half spins behind
// the child, and the child, which must be opaque, covers all of it but a `width`-wide ring.
import { useState } from 'react';
import { View } from 'react-native';
import Animated, { useReducedMotion } from 'react-native-reanimated';
import { cn } from '../../lib/utils';

const SPIN = { from: { transform: [{ rotate: '0deg' }] }, to: { transform: [{ rotate: '360deg' }] } };
// The colours along the beam, from its fading tail on the left to its hot head on the right.
// The head is the half's straight edge, which leads as the square turns clockwise, so it
// stays crisp at every angle.
const BEAM =
  'linear-gradient(90deg, transparent 12%, rgb(50, 200, 80) 30%, rgb(40, 140, 255) 46%, ' +
  'rgb(180, 40, 240) 60%, rgb(255, 50, 100) 72%, rgb(255, 120, 40) 86%, rgb(255, 210, 90) 100%)';

// active: whether the beam shows; it fades in and out and stops turning while hidden.
// radius: the child's corner radius (rounded-xl is 12). duration: seconds per turn.
function BorderBeam({ active = true, width = 2, radius = 12, duration = 3.3, className, children }) {
  const [size, setSize] = useState(null);
  // Turns three times slower for people who asked their phone for less motion, as the original does.
  const reduceMotion = useReducedMotion();
  // The square's side is the child's diagonal, so it covers every corner at any angle.
  const side = size && Math.hypot(size.width, size.height);
  return (
    <View
      className={cn('overflow-hidden bg-border', className)}
      style={{ padding: width, borderRadius: radius + width }}
      onLayout={(e) => setSize(e.nativeEvent.layout)}
    >
      {side ? (
        <Animated.View
          style={{
            position: 'absolute',
            width: side,
            height: side,
            left: (size.width - side) / 2,
            top: (size.height - side) / 2,
            opacity: active ? 1 : 0,
            transitionProperty: 'opacity',
            transitionDuration: '0.6s',
            animationName: SPIN,
            animationDuration: `${duration * (reduceMotion ? 3 : 1)}s`,
            animationIterationCount: 'infinite',
            animationTimingFunction: 'linear',
            animationPlayState: active ? 'running' : 'paused',
          }}
        >
          <View style={{ height: '50%', backgroundImage: BEAM }} />
        </Animated.View>
      ) : null}
      {children}
    </View>
  );
}

export { BorderBeam };
