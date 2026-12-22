import { useForm, Controller } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { View } from "react-native";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Text } from "./ui/text";

const schema = z.object({
  name: z.string(),
  password: z.string(),
  osType: z.enum(["iOS", "Android"]),
  
});

export default function DeviceRegistryForm() {
  const {
    control,
    handleSubmit,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  const onSubmit = (data) => console.log(data);

  return (
    <View className="gap-3">
      <Controller
        control={control}
        name="email"
        render={({ field: { onChange, onBlur, value } }) => (
          <Input
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
            autoCapitalize="none"
            keyboardType="email-address"
            placeholder="Email"
          />
        )}
      />
      {errors.email && <Text className="text-sm text-destructive">{errors.email.message}</Text>}

      <Controller
        control={control}
        name="password"
        render={({ field: { onChange, onBlur, value } }) => (
          <Input
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
            secureTextEntry
            placeholder="Password"
          />
        )}
      />
      {errors.password && <Text className="text-sm text-destructive">{errors.password.message}</Text>}

      <Button onPress={handleSubmit(onSubmit)}>
        <Text>Log in</Text>
      </Button>
    </View>
  );
}