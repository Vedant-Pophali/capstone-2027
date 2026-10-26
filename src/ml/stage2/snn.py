import torch
import torch.nn as nn

try:
    import snntorch as snn
    from snntorch import surrogate
    HAS_SNNTORCH = True
except ImportError:
    HAS_SNNTORCH = False

class FallbackLIF(nn.Module):
    """Pure PyTorch Leaky Integrate-and-Fire neuron when snntorch is not installed."""
    def __init__(self, beta=0.95, threshold=1.0):
        super().__init__()
        self.beta = beta
        self.threshold = threshold

    def init_leaky(self):
        return torch.tensor(0.0)

    def forward(self, cur, mem):
        if not isinstance(mem, torch.Tensor) or mem.shape != cur.shape:
            mem = torch.zeros_like(cur)
        # Leaky membrane potential integration
        mem = self.beta * mem + cur
        spike = (mem >= self.threshold).float()
        # Reset membrane potential on spike
        mem = mem * (1.0 - spike)
        return spike, mem

class TimingSNN(nn.Module):
    """
    Unsupervised Spiking Neural Network for CAN bus timing anomalies.
    Only analyzes Inter-Arrival Time (IAT).
    """
    def __init__(self):
        super(TimingSNN, self).__init__()
        
        # Leaky Integrate-and-Fire parameters
        self.beta = 0.95
        self.fc = nn.Linear(1, 1)
        
        if HAS_SNNTORCH:
            spike_grad = surrogate.fast_sigmoid(slope=25)
            self.lif = snn.Leaky(beta=self.beta, spike_grad=spike_grad)
        else:
            self.lif = FallbackLIF(beta=self.beta)
        
    def forward(self, x):
        # x is the sequence of IATs. 
        # Shape expected: (Time_Steps, Batch, 1)
        mem = self.lif.init_leaky()
        
        spk_rec = []
        mem_rec = []
        
        for step in range(x.size(0)):
            cur = self.fc(x[step])
            spk, mem = self.lif(cur, mem)
            spk_rec.append(spk)
            mem_rec.append(mem)
            
        return torch.stack(spk_rec, dim=0), torch.stack(mem_rec, dim=0)

    def detect_anomaly(self, spike_train, threshold_high=15, threshold_low=2):
        """
        Unsupervised anomaly detection based on total spike count.
        If the timing (IAT) causes too many spikes (DoS) or too few (Drop), it flags True.
        """
        total_spikes = spike_train.sum().item()
        
        # If the rate deviates heavily from normal rhythm, flag as anomaly
        if total_spikes > threshold_high or total_spikes < threshold_low:
            return True
        return False
