from django import forms


class ConfigurationForm(forms.Form):
    model_name = forms.CharField(max_length=100)
    temperature = forms.FloatField(min_value=0, max_value=2)
    context_tokens = forms.IntegerField(min_value=2048, max_value=131072)
    timeout_s = forms.IntegerField(min_value=5, max_value=200)
