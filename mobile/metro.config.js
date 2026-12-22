const { getDefaultConfig } = require('expo/metro-config');
const { withNativeWind } = require('nativewind/metro');

// inlineRem 16: the shadcn components (src/components/ui) are sized for a 16px rem;
// NativeWind's own default on phones is 14.
module.exports = withNativeWind(getDefaultConfig(__dirname), { input: './global.css', inlineRem: 16 });
