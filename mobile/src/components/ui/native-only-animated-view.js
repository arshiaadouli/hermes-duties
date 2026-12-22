// shadcn/ui for React Native (React Native Reusables, the nativewind registry), with the
// TypeScript types removed. A helper of dialog.js: on a phone it animates what is inside it;
// in a browser it shows its children as they are, and CSS animates them.
import { Platform, Pressable } from 'react-native';
import Animated from 'react-native-reanimated';

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

function NativeOnlyAnimatedView(props) {
  if (Platform.OS === 'web') {
    return <>{props.children}</>;
  }
  if (props.as === 'Pressable') {
    return <AnimatedPressable {...props} />;
  }
  return <Animated.View {...props} />;
}

export { NativeOnlyAnimatedView };
