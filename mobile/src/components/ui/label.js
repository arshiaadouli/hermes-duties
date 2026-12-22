// shadcn/ui for React Native (React Native Reusables, the nativewind registry), with the
// TypeScript types removed. https://reactnativereusables.com/docs/components/label
import * as LabelPrimitive from '@rn-primitives/label';
import { Platform } from 'react-native';
import { cn } from '../../lib/utils';

// In a browser, htmlFor="<the input's id>" makes a click on the label focus the input.
// On a phone, give it an onPress that does the same.
function Label({ className, onPress, onLongPress, onPressIn, onPressOut, disabled, ...props }) {
  return (
    <LabelPrimitive.Root
      className={cn(
        'flex select-none flex-row items-center gap-2',
        Platform.select({
          web: 'cursor-default leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-50 group-data-[disabled=true]:pointer-events-none group-data-[disabled=true]:opacity-50',
        }),
        disabled && 'opacity-50'
      )}
      onPress={onPress}
      onLongPress={onLongPress}
      onPressIn={onPressIn}
      onPressOut={onPressOut}
      disabled={disabled}
    >
      <LabelPrimitive.Text
        className={cn('text-foreground text-sm font-medium', Platform.select({ web: 'leading-none' }), className)}
        {...props}
      />
    </LabelPrimitive.Root>
  );
}

export { Label };
