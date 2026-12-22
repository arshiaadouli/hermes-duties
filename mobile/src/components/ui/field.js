// shadcn/ui's Field, ported by hand: React Native Reusables has none.
// https://ui.shadcn.com/docs/components/field
import { View } from 'react-native';
import { cn } from '../../lib/utils';
import { Label } from './label';

// shortcut: only Field (vertical) and FieldLabel; add FieldDescription, FieldError and the
// rest when a screen needs them.
function Field({ className, ...props }) {
  return <View role="group" className={cn('w-full gap-3', className)} {...props} />;
}

const FieldLabel = Label;

export { Field, FieldLabel };
