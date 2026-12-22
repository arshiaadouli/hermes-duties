import { UIManager } from 'react-native';
import NativeContextMenu from 'react-native-context-menu-view';

// Expo Go doesn't bundle this native view; without it, render the children plain.
export default UIManager.hasViewManagerConfig('ContextMenu') ? NativeContextMenu : ({ children }) => children;
