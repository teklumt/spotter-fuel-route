from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text="'City, ST', 5-digit ZIP, street address, or 'lat,lon'")
    finish = serializers.CharField(max_length=200)
    start_fuel_percent = serializers.FloatField(
        required=False, default=100.0, min_value=0.0, max_value=100.0,
        help_text="Tank level at departure. Default: full tank.",
    )
    stop_penalty = serializers.FloatField(
        required=False, default=None, min_value=0.0, max_value=1000.0, allow_null=True,
        help_text="USD cost charged per fuel stop to avoid tiny top-ups. 0 = cheapest fuel only.",
    )
    include_geometry = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        if attrs["start"].strip().lower() == attrs["finish"].strip().lower():
            raise serializers.ValidationError("Start and finish must be different locations.")
        return attrs
