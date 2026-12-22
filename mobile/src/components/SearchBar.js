import { useEffect } from "react";
import { View } from "react-native";
import MaterialIcons from "@expo/vector-icons/MaterialIcons";
import { useSelector } from "react-redux";
import { searchNotificationMessagesByKeyword } from "../api";
import { API_KEY } from "../config";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

// The theme's muted-foreground: the icon font takes no className.
const ICON_COLOR = "#737373";

// onResults gets notification-linked matches grouped by notification id, or null when empty.
export function SearchInput({ searchedKeyword, setSearchedKeyword, onResults }) {
    // Who is signed in: the search is among the messages of their notifications.
    const userId = useSelector((state) => state.account?.id);
    useEffect(() => {
        const keyword = searchedKeyword.trim();
        if (!keyword) {
            onResults(null);
            return;
        }
        let stale = false; // a newer keyword was typed before this answer came back
        searchNotificationMessagesByKeyword(keyword, API_KEY, undefined, userId)
            .then((groups) => stale || onResults(groups))
            .catch((error) => console.error("Error fetching messages:", error));
        return () => {
            stale = true;
        };
    }, [searchedKeyword, userId]);
    return (
        <View className="mb-3 justify-center">
            <Input
                className="px-10"
                placeholder="Search messages"
                value={searchedKeyword}
                onChangeText={setSearchedKeyword}
                returnKeyType="search"
                autoCapitalize="none"
                autoCorrect={false}
                aria-label="Search messages"
            />
            {/* After the box, so they are drawn over its white fill. */}
            <View className="pointer-events-none absolute left-3">
                <MaterialIcons name="search" size={20} color={ICON_COLOR} />
            </View>
            {searchedKeyword ? (
                <Button
                    variant="ghost"
                    size="icon"
                    className="absolute right-0"
                    onPress={() => setSearchedKeyword("")}
                    aria-label="Clear search"
                >
                    <MaterialIcons name="close" size={18} color={ICON_COLOR} />
                </Button>
            ) : null}
        </View>
    );
}
