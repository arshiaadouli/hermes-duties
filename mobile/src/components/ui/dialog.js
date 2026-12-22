// shadcn/ui for React Native (React Native Reusables, the nativewind registry), with the
// TypeScript types removed. https://reactnativereusables.com/docs/components/dialog
//
// A modal: a window over the screen, which a press outside it, its X or the back button closes.
//
//   <Dialog>
//     <DialogTrigger asChild><Button><Text>Open</Text></Button></DialogTrigger>
//     <DialogContent>
//       <DialogHeader>
//         <DialogTitle>Title</DialogTitle>
//         <DialogDescription>What this is about.</DialogDescription>
//       </DialogHeader>
//       <DialogFooter>
//         <DialogClose asChild><Button><Text>OK</Text></Button></DialogClose>
//       </DialogFooter>
//     </DialogContent>
//   </Dialog>
//
// To open it from code instead of a trigger: <Dialog open={open} onOpenChange={setOpen}>.
// On a phone the window is drawn by the <PortalHost /> in App.js, so it has the store and
// Clerk, but not the screen's navigation: pass that in as a prop.
import * as DialogPrimitive from '@rn-primitives/dialog';
import * as React from 'react';
import { Platform, Text, View } from 'react-native';
import { FadeIn, FadeOut, ReduceMotion } from 'react-native-reanimated';
import { FullWindowOverlay as RNFullWindowOverlay } from 'react-native-screens';
import { cn } from '../../lib/utils';
import { NativeOnlyAnimatedView } from './native-only-animated-view';

const Dialog = DialogPrimitive.Root;

const DialogTrigger = DialogPrimitive.Trigger;

const DialogPortal = DialogPrimitive.Portal;

const DialogClose = DialogPrimitive.Close;

const FullWindowOverlay = Platform.OS === 'ios' ? RNFullWindowOverlay : React.Fragment;

function DialogOverlay({ className, children, onPress, ...props }) {
  const { onOpenChange } = DialogPrimitive.useRootContext();

  function onOverlayPress(event) {
    onPress?.(event);
    if (event.target === event.currentTarget && !event.isDefaultPrevented()) {
      onOpenChange(false);
    }
  }

  return (
    <FullWindowOverlay>
      <DialogPrimitive.Overlay
        className={cn(
          'absolute bottom-0 left-0 right-0 top-0 flex items-center justify-center bg-black/50 p-2',
          Platform.select({
            web: 'animate-in fade-in-0 fixed cursor-default [&>*]:cursor-auto',
          }),
          className
        )}
        {...props}
        onPress={Platform.select({ web: onOverlayPress, native: onPress })}
        asChild={Platform.OS !== 'web'}
      >
        <NativeOnlyAnimatedView
          entering={FadeIn.duration(200).reduceMotion(ReduceMotion.System)}
          exiting={FadeOut.duration(150).reduceMotion(ReduceMotion.System)}
          as="Pressable"
        >
          <NativeOnlyAnimatedView
            entering={FadeIn.delay(50).reduceMotion(ReduceMotion.System)}
            exiting={FadeOut.duration(150).reduceMotion(ReduceMotion.System)}
          >
            <>{children}</>
          </NativeOnlyAnimatedView>
        </NativeOnlyAnimatedView>
      </DialogPrimitive.Overlay>
    </FullWindowOverlay>
  );
}

function DialogContent({ className, portalHost, children, ...props }) {
  return (
    <DialogPortal hostName={portalHost}>
      <DialogOverlay>
        <DialogPrimitive.Content
          className={cn(
            'bg-card border-border z-50 mx-auto flex w-full max-w-[calc(100%-2rem)] flex-col gap-4 rounded-lg border p-6 shadow-lg shadow-black/5 sm:max-w-lg',
            Platform.select({
              web: 'animate-in fade-in-0 zoom-in-95 duration-200',
            }),
            className
          )}
          {...props}
        >
          <>{children}</>
          <DialogPrimitive.Close
            className={cn(
              'absolute right-4 top-4 rounded opacity-70 active:opacity-100',
              Platform.select({
                web: 'ring-offset-background focus:ring-ring data-[state=open]:bg-accent transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-offset-2',
              })
            )}
            hitSlop={12}
          >
            {/* An X drawn as two views, as HeaderMenu draws its bars. The registry's icon is
                from lucide-react-native, which needs react-native-svg and so a new development build. */}
            <View className="web:pointer-events-none size-4 shrink-0 items-center justify-center">
              <View className="bg-accent-foreground absolute h-[1.5px] w-3 rotate-45 rounded-full" />
              <View className="bg-accent-foreground absolute h-[1.5px] w-3 -rotate-45 rounded-full" />
            </View>
            <Text className="sr-only">Close</Text>
          </DialogPrimitive.Close>
        </DialogPrimitive.Content>
      </DialogOverlay>
    </DialogPortal>
  );
}

function DialogHeader({ className, ...props }) {
  return <View className={cn('flex flex-col gap-2 text-center sm:text-left', className)} {...props} />;
}

function DialogFooter({ className, ...props }) {
  return <View className={cn('flex flex-col-reverse gap-2 sm:flex-row sm:justify-end', className)} {...props} />;
}

function DialogTitle({ className, ...props }) {
  return (
    <DialogPrimitive.Title
      className={cn('text-foreground text-lg font-semibold leading-none', className)}
      {...props}
    />
  );
}

function DialogDescription({ className, ...props }) {
  return <DialogPrimitive.Description className={cn('text-muted-foreground text-sm', className)} {...props} />;
}

export {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogOverlay,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
};
