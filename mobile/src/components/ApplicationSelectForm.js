import React, { useState, useEffect } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  View,
} from "react-native";
import { listApplications } from "../api";
import { API_KEY } from "../config";
import { Text } from "./ui/text";
import { cn } from "../lib/utils";
import { getItem, setItem } from "../../src/localStorage";

function RadioButton({ label, selected, onPress }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="radio"
      accessibilityLabel={label}
      accessibilityState={{ checked: selected }}
      className={cn(
        "flex-row items-center gap-3 rounded-lg border px-4 py-3 active:opacity-70",
        selected ? "border-primary bg-accent" : "border-border bg-card",
      )}
    >
      <View
        className={cn(
          "size-5 items-center justify-center rounded-full border-2",
          selected ? "border-primary" : "border-muted-foreground",
        )}
      >
        {selected && <View className="size-2.5 rounded-full bg-primary" />}
      </View>
      <Text
        className={cn(
          "flex-1",
          selected ? "font-semibold" : "text-muted-foreground",
        )}
      >
        {label}
      </Text>
    </Pressable>
  );
}
const ApplicationSelectForm = () => {
  const [applications, setApplications] = useState([]);
  const [selectedId, setSelectedId] = useState(null);

  useEffect(() => {
    getItem("selectedApplication").then(setSelectedId);
    const fetchApplications = async () => {
      try {
        const apps = await listApplications(API_KEY);
        setApplications(apps);
      } catch (error) {
        console.error("Error fetching applications:", error);
      }
    };

    fetchApplications();
  }, []);
  //   const handleSubmit = (application) => {
  //     // Handle form submission logic here
  //     console.log("Selected application:", selected);
  //     // setLocalStor-0age("selectedApplication", selected);
  //   };

  const handleSelect = async (application) => {
    try {
      setSelectedId(application?.id);
      await setItem("selectedApplication", application?.id);
      console.log(
        "Selected application saved to local storage:",
        application?.id,
      );
    } catch (error) {
      console.error(
        "Error saving selected application to local storage:",
        error,
      );
    }
  };
  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : "height"}
    >
      <ScrollView contentContainerClassName="gap-2">
        {applications.map((app) => (
          <RadioButton
            key={app.id}
            label={app.name}
            selected={selectedId === app.id}
            onPress={() => handleSelect(app)}
          />
        ))}
      </ScrollView>
    </KeyboardAvoidingView>
  );
};

export default ApplicationSelectForm;
