// shadcn/ui's ButtonGroup, ported by hand: React Native Reusables has none.
// https://ui.shadcn.com/docs/components/button-group
import * as React from 'react';
import { View } from 'react-native';
import { cn } from '../../lib/utils';
import { Input } from './input';

// The web one joins its children with CSS child selectors ([&>*:not(:first-child)]),
// which NativeWind does not have on a phone, so the classes are put on each child here.
// shortcut: horizontal only, no ButtonGroupText/ButtonGroupSeparator; add them when a screen needs one.
function ButtonGroup({ className, children, ...props }) {
  const items = React.Children.toArray(children);
  return (
    <View role="group" className={cn('flex-row items-stretch', className)} {...props}>
      {items.map((child, i) =>
        React.cloneElement(child, {
          className: cn(
            child.type === Input && 'flex-1',
            i > 0 && 'rounded-l-none border-l-0',
            i < items.length - 1 && 'rounded-r-none',
            child.props.className
          ),
        })
      )}
    </View>
  );
}

export { ButtonGroup };
